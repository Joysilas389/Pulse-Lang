"""The coding friend: explains a Pulse error in plain words and offers fixes it can apply.

For every problem it gives
  * what happened, in plain words, about this exact line;
  * why Pulse stops it (usually a patient-safety reason);
  * what Pulse expects, with a wrong and a right example;
  * fixes that can be applied with one tap (each one is a list of text edits).

It needs no AI and no network, so it works the same in Argon on a computer, in the
browser and in the terminal (`pulse explain FILE`). Fixes are only offered when they are
mechanical and certain; for everything else the friend explains and shows an example.
"""
from __future__ import annotations

import re

from .lexer import KEYWORDS, tokenize
from .units import UNITS

# ---- what each kind of error means -------------------------------------------------------
# kind: (title, why Pulse stops it, what Pulse expects, wrong example, right example)
KINDS = {
    "SyntaxError": (
        "Pulse can't read this line",
        "Pulse reads the whole program before running any of it, so a program that is "
        "half-understood never runs on a patient.",
        "Every '(' needs a ')', every '{' needs a '}', and names can't be Pulse's own words.",
        "echo (2 kg + 1 kg;", "echo (2 kg + 1 kg);"),
    "NameError": (
        "Pulse doesn't know this name",
        "A misspelt name could quietly use the wrong value, such as another patient's dose. "
        "Pulse stops instead of guessing.",
        "Declare a variable before you use it, and spell it the same way each time.",
        "var dose = 5 mg;\necho dosee;", "var dose = 5 mg;\necho dose;"),
    "TypeError": (
        "The wrong kind of value is used here",
        "Mixing up text and numbers, or leaving out an argument, gives wrong answers that "
        "look right. Pulse catches it before anything runs.",
        "Give each variable, argument and answer the kind of value it was declared with.",
        'Number age = "forty";', "Number age = 40;"),
    "UnitError": (
        "The units don't match",
        "Adding milligrams to millilitres, or comparing a dose to a bare number, is how "
        "tenfold dosing errors happen. Pulse checks units like a pharmacist would.",
        "Only combine quantities of the same kind (mass with mass, volume with volume), and "
        "write the unit after every number that has one. Pulse converts g to mg for you.",
        "if (dose > 4000) { ... }", "if (dose > 4000 mg) { ... }"),
    "NominalTypeError": (
        "Two values share a unit but mean different things",
        "Systolic and diastolic pressure are both mmHg, but swapping them changes a decision.",
        "Keep values with different meanings apart; convert with .to(mmHg) only if you mean it.",
        "Systolic s = diastolic;", "mmHg s = diastolic.to(mmHg);"),
    "PHILeak": (
        "Patient data would leave the program",
        "Names, IDs and anything worked out from them are confidential. Printing, logging or "
        "sending them anywhere would breach patient privacy, so Pulse refuses to compile it.",
        "Show a pseudonym or de-identified data instead, or release one result on purpose "
        "with declassify(..., reason: \"...\"), which pulse audit lists.",
        "echo p.name;", "echo pseudonymize(p.name);"),
    "SafetyCage": (
        "An AI suggestion isn't fenced in",
        "An AI model can be confidently wrong. Pulse only lets its answers through inside "
        "constraints that you wrote.",
        "Give the agent function constraints, and check the result before it is used.",
        "", ""),
    "Explainability": (
        "An AI answer needs a reason",
        "Clinicians must be able to see why a suggestion was made.",
        'Return the answer with because "...".',
        "return dose;", 'return dose because "15 mg/kg, capped at 1 g";'),
    "LimitError": (
        "A value is outside the limits you set",
        "Limits catch impossible values, such as a 900 kg child, before they reach a dose.",
        "Use a value inside the field's limit, or fix the limit if it is wrong.",
        "", ""),
    "PhysiologicalLimit": (
        "A value is outside what a human body can have",
        "An impossible reading usually means a typo or the wrong unit.",
        "Check the number and its unit.",
        "", ""),
    "MissingCase": (
        "Some cases aren't handled",
        "A value that falls through every rule gets no decision at all, which is unsafe in "
        "triage or dosing.",
        "Cover every value: close gaps between bands, list every enum value, or add an "
        "'else -> ...' arm.",
        "match w { < 2 kg -> \"a\"\n          > 3 kg -> \"b\" }",
        "match w { < 2 kg -> \"a\"\n          >= 2 kg -> \"b\" }"),
    "BandOverlap": (
        "Two bands overlap",
        "If a value matches two bands, which rule applies is unclear.",
        "Make each band stop where the next starts: write a ..< b, then b .. c.",
        "90 mmHg .. 140 mmHg\n140 mmHg .. 180 mmHg", "90 mmHg ..< 140 mmHg\n140 mmHg .. 180 mmHg"),
    "ContractViolation": (
        "A function was called with values it doesn't accept",
        "The function promised to work only when its 'requires' conditions hold. Calling it "
        "otherwise could give a dangerous answer.",
        "Check the value before the call, or call it only when the condition holds.",
        "dose(0.5 kg)", "if (w >= 2 kg) { echo dose(w); }"),
    "TransitionError": (
        "A step happened out of order",
        "The state machine only allows the steps you declared, so a step can't be skipped.",
        "Do the steps in the order the machine allows, or add the event you need.",
        "b.give_antibiotics();   // before cultures", "b.take_cultures();\nb.give_antibiotics();"),
    "ConstError": (
        "A constant can't be changed",
        "Constants hold values that must stay fixed, such as a maximum daily dose.",
        "Use var for a value that changes, and const only for one that never does.",
        "const MAX = 4 g;\nMAX = 5 g;", "var limit = 4 g;\nlimit = 5 g;"),
    "AssertionFailed": (
        "A test's check failed",
        "The code doesn't do what the test says it should.",
        "Fix the code, or the test if its expectation is wrong.",
        "", ""),
    "LoopLimit": (
        "A loop never ended",
        "A program that runs forever would freeze the ward system.",
        "Make sure the loop's condition becomes false.",
        "while (n > 0) { echo n; }", "while (n > 0) { echo n; n -= 1; }"),
    "RecursionLimit": (
        "A function called itself too many times",
        "A function that keeps calling itself never finishes; Pulse stops it after 200 nested calls.",
        "Give the function a case that returns without calling itself, and make each call get closer to it.",
        "function Number f(Number n) { return f(n); }",
        "function Number f(Number n) {\n    if (n <= 0) { return 0; }\n    return 1 + f(n - 1);\n}"),
    "RegexError": (
        "The text pattern can't be read",
        "A pattern that means different things to different tools could match the wrong codes.",
        "Escape special characters with a backslash (\\. for a dot, \\{ for a brace), close every [ and (, "
        "and write counts like {2} or {1,3}.",
        "'J18.9{x}'", "'J18\\.9'"),
    "TraceError": (
        "A requirement or hazard isn't covered",
        "Safety standards ask that every requirement has code and a test, and every hazard a control.",
        "Add 'satisfies NAME' to the code that does it and 'verifies NAME' to a test.",
        "", ""),
    "SecretInCode": (
        "A password or key is written in the code",
        "Code is copied and shared; a secret in it is no longer secret.",
        "Read secrets from the environment, never from the code.",
        "", ""),
    "CodeError": (
        "A medical code is not valid",
        "A wrong ICD or LOINC code files the result under the wrong condition or test.",
        "Use a valid code; the check digit and format are checked.",
        "", ""),
    "DataError": (
        "The data could not be read",
        "Pulse won't guess when a file or message is missing or malformed.",
        "Check the file name and its contents.",
        "", ""),
    "IndexError": (
        "A list position doesn't exist",
        "Reading past the end of a list would use a value that isn't there.",
        "Positions start at 0 and stop at length - 1.",
        "echo doses[2];   // only 2 doses", "echo doses[1];"),
    "ArithmeticError": (
        "The sum can't be worked out",
        "Dividing by zero gives no real answer.",
        "Check the divisor is not zero first.",
        "", ""),
}
GENERAL = ("Pulse found a problem",
           "Pulse checks programs before they run so mistakes are caught early.",
           "Read the message and the hint; they say what to change.", "", "")

# ---- what a unit is, in plain words -----------------------------------------------------
_DIMENSION_WORDS = {
    "mass": "a mass (weight)", "volume": "a volume", "length": "a length", "time": "a time",
    "temperature": "a temperature", "pressure": "a pressure", "amount": "an amount of substance",
    "Number": "a plain number with no unit",
}

# Unit names people type, and the name Pulse uses.
UNIT_SPELLINGS = {
    "seconds": "s", "second": "s", "sec": "s", "secs": "s", "minutes": "min", "minute": "min",
    "mins": "min", "hrs": "h", "hr": "h", "kilograms": "kg", "kilogram": "kg", "kgs": "kg",
    "grams": "g", "gram": "g", "milligrams": "mg", "milligram": "mg", "mgs": "mg",
    "micrograms": "mcg", "microgram": "mcg", "ug": "mcg", "litres": "L", "liters": "L",
    "litre": "L", "liter": "L", "l": "L", "ml": "mL", "millilitres": "mL", "milliliters": "mL",
    "dl": "dL", "celsius": "degC", "C": "degC", "degc": "degC", "centimetres": "cm",
    "centimeters": "cm", "metres": "m", "meters": "m", "mmhg": "mmHg", "kpa": "kPa",
    "units": "IU", "iu": "IU", "BPM": "bpm", "pct": "percent",
}

# Pulse's own words used as names, and a name to use instead.
KEYWORD_RENAMES = {"type": "kind", "object": "item", "review": "review_note", "in": "inside",
                   "self": "me", "none": "nothing", "null": "nothing", "this": "current",
                   "action": "step", "agent": "helper", "limit": "max_value", "require": "needed",
                   "constraint": "rule", "because": "reason", "import": "source",
                   "class": "group", "for": "target", "if": "condition", "let": "value",
                   "var": "value", "function": "fn", "return": "result", "not": "negated",
                   "and": "both", "or": "either", "while": "during", "try": "attempt"}


def _line(source: str, n: int) -> str:
    lines = source.split("\n")
    return lines[n - 1] if 1 <= n <= len(lines) else ""


def _fix(title: str, edits: list, source: str) -> dict:
    """A fix: edits are (line, col, end_col, new_text), applied from the last to the first."""
    edits = sorted(edits, key=lambda e: (e[0], e[1]), reverse=True)
    lines = source.split("\n")
    first = min(e[0] for e in edits)
    before = lines[first - 1] if 1 <= first <= len(lines) else ""
    new_lines = list(lines)
    for ln, col, end, text in edits:
        if 1 <= ln <= len(new_lines):
            s = new_lines[ln - 1]
            new_lines[ln - 1] = s[:col - 1] + text + s[end - 1:]
        elif ln == len(new_lines) + 1:
            new_lines.append(text)
    after = "\n".join(new_lines).split("\n")
    shown_after = after[first - 1] if 1 <= first <= len(after) else ""
    return {"title": title, "edits": [{"line": ln, "col": c, "end": e, "new": t} for ln, c, e, t in edits],
            "before": before, "after": shown_after}


def _units_in(message: str) -> list:
    """[(unit, dimension)] from messages like 'cannot add kg [mass] and mL [volume]'."""
    return re.findall(r"([\w/%.^]+) \[([\w ]+)\]", message) + (
        [("Number", "Number")] if re.search(r"\band Number\b|\bNumber and\b|got Number", message) else [])


def _plain_units(message: str) -> str:
    parts = []
    for unit, dim in _units_in(message):
        if unit == "Number":
            parts.append("a bare number has no unit")
        else:
            parts.append(f"{unit} is {_DIMENSION_WORDS.get(dim, dim)}")
    return "; ".join(parts)


def _function_span(toks, start_index: int):
    """Token indexes from start_index to the end of the function's body block."""
    depth, seen_body = 0, False
    for j in range(start_index, len(toks)):
        t = toks[j]
        if t.kind == "SYMBOL" and t.value == "{":
            depth += 1
            seen_body = True
        elif t.kind == "SYMBOL" and t.value == "}":
            depth -= 1
            if seen_body and depth == 0:
                return j
    return len(toks) - 1


def explain(source: str, kind: str, message: str, line: int = 0, col: int = 0, hint: str | None = None,
            path: str = "program.pulse") -> dict:
    """Plain-language help for one problem, with fixes when they are certain."""
    title, why, expected, wrong, right = KINDS.get(kind, GENERAL)
    text = _line(source, line)
    what = (message[0].upper() + message[1:]) if re.match(r"[a-z]+ ", message or "") else (message or title)
    fixes: list = []
    msg = message or ""

    # ---- specific situations, most specific first ----------------------------------------
    if kind == "UnitError":
        plain = _plain_units(msg)
        if plain:
            what = f"{what}. In plain words: {plain}."
        m = re.search(r"write e\.g\. '([\d.]+) (\S+)'", hint or "")
        unit = None
        if "Number" in msg:
            found = [u for u, d in _units_in(msg) if u != "Number"]
            unit = found[0] if found else (m.group(2) if m else None)
        if unit:
            for num in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.]|\s*[A-Za-z_(])", text):
                if num.start() + 1 >= col:
                    fixes.append(_fix(f"Write {num.group(1)} {unit}", [(line, num.end() + 1, num.end() + 1, f" {unit}")], source))
                    break
            if not fixes:
                for num in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.]|\s*[A-Za-z_(])", text):
                    fixes.append(_fix(f"Write {num.group(1)} {unit}", [(line, num.end() + 1, num.end() + 1, f" {unit}")], source))
                    break
            expected = f"Write the unit after the number, like {m.group(1) if m else '4000'} {unit}. " + expected

    if kind == "NameError":
        m = re.match(r"'([^']+)' is not defined", msg)
        word = m.group(1) if m else None
        if word and (word in UNIT_SPELLINGS or word.lower() in UNIT_SPELLINGS):
            unit = UNIT_SPELLINGS.get(word) or UNIT_SPELLINGS.get(word.lower())
            if unit in UNITS:
                title = "Pulse writes this unit differently"
                what = f"'{word}' isn't a unit name Pulse knows. Pulse writes it as {unit}."
                why = "Each unit has exactly one short name, so 'mg' can never be misread as 'mcg'."
                expected = f"Write {unit}, for example 5 {unit}."
                wrong, right = f"5 {word}", f"5 {unit}"
                i = text.find(word, max(col - 1, 0))
                if i < 0:
                    i = text.find(word)
                if i >= 0:
                    fixes.append(_fix(f"Change '{word}' to '{unit}'", [(line, i + 1, i + 1 + len(word), unit)], source))
                hint = None
        if hint and not fixes and word:
            m2 = re.search(r"did you mean '([^']+)'", hint)
            if m2 and m2.group(1) not in ("records",):
                i = text.find(word, max(col - 1, 0))
                if i >= 0:
                    fixes.append(_fix(f"Change '{word}' to '{m2.group(1)}'",
                                      [(line, i + 1, i + 1 + len(word), m2.group(1))], source))
                    what = f"'{word}' isn't defined. You probably meant '{m2.group(1)}'."
        if word and not fixes and "built-in function" in msg:
            title = "This is the name of one of Pulse's own functions"
            what = (f"'{word}' is a function Pulse already has, not a variable, so it has no value on its own. "
                    f"Use it with brackets, {word}(...), or give your own value a different name.")
            why = "A function and a value are different things; mixing them up would print or use nonsense."
            expected = f"Call it as {word}(...), or declare your own variable first, e.g. var my_{word} = ...;"
            wrong, right = f"echo {word};", f"var my_{word} = 3;\necho my_{word};"
        elif word and not fixes:
            what = (f"'{word}' isn't defined anywhere above this line. Declare it first, for example "
                    f"var {word} = ...; or check the spelling.")

    if kind == "SyntaxError":
        # a Pulse keyword used as a name, e.g. function f(String type)
        try:
            toks = [t for t in tokenize(source) if t.kind != "EOF"]
        except Exception:  # noqa: BLE001  (the code may not even tokenize; then no keyword fix)
            toks = []
        kw = None
        for j, t in enumerate(toks):
            if t.line == line and t.kind == "KEYWORD" and t.value in KEYWORD_RENAMES and j > 0 \
                    and toks[j - 1].kind == "IDENT" and toks[j - 1].line == line and t.col >= col - 1 \
                    and j + 1 < len(toks) and toks[j + 1].kind == "SYMBOL" and toks[j + 1].value in (",", ")", "=", ";"):
                kw = (j, t)
                break
        if kw:
            j, t = kw
            new = KEYWORD_RENAMES[t.value]
            title = f"'{t.value}' is one of Pulse's own words"
            what = f"'{t.value}' is a word Pulse keeps for itself, so it can't be used as a name."
            why = "Pulse's own words always mean the same thing, so code reads the same everywhere."
            expected = f"Pick another name, for example '{new}'."
            wrong, right = f"function Text f(String {t.value}) {{ ... }}", f"function Text f(String {new}) {{ ... }}"
            end = _function_span(toks, j)
            edits = [(x.line, x.col, x.col + len(t.value), new) for x in toks[j:end + 1]
                     if x.kind == "KEYWORD" and x.value == t.value]
            fixes.append(_fix(f"Rename '{t.value}' to '{new}'" + (f" ({len(edits)} places)" if len(edits) > 1 else ""),
                              edits, source))
        elif re.search(r"expected '\)', found '='", msg):
            title = "One = sets a value; two == compares"
            what = "Inside a condition you compare, so write == (two equals signs). One = means 'set to'."
            why = "Setting a value by accident inside a check is a classic bug: the check always passes."
            expected = "Use == to compare, and = only to set a variable."
            wrong, right = "if (x = 5) { ... }", "if (x == 5) { ... }"
            i = col - 1
            if 0 <= i < len(text) and text[i] == "=":
                fixes.append(_fix("Change = to ==", [(line, col, col + 1, "==")], source))
        elif re.search(r"expected '\)', found", msg):
            what = "A '(' was opened but not closed before this point."
            if col >= 1:
                fixes.append(_fix("Add the missing )", [(line, col, col, ")")], source))
        elif re.search(r"expected '\]', found", msg):
            what = "A '[' was opened but not closed before this point."
            fixes.append(_fix("Add the missing ]", [(line, col, col, "]")], source))
        elif msg.startswith("missing '}'"):
            what = "A '{' was opened but never closed. Every block needs its closing '}'."
            n = len(source.split("\n"))
            last = source.split("\n")[-1]
            if last.strip() == "":
                fixes.append(_fix("Add the missing } at the end", [(n, 1, 1, "}")], source))
            else:
                fixes.append(_fix("Add the missing } at the end", [(n, len(last) + 1, len(last) + 1, "\n}")], source))
        elif "strings are not allowed inside" in msg:
            title = "Text can't go inside { } in a string"
            what = "Inside \"...{ }...\" only names and sums can go, not more text in quotes."
            expected = "Join the text with + instead, or put the text in a variable first."
            wrong, right = 'echo "Dose: {"high"}";', 'var level = "high";\necho "Dose: {level}";'

    if kind == "TypeError":
        m = re.search(r"expected Number, got Text", msg)
        if m:
            q = re.search(r'"(-?\d+(?:\.\d+)?)"', text)
            if q:
                fixes.append(_fix(f"Use the number {q.group(1)} without quotes",
                                  [(line, q.start() + 1, q.end() + 1, q.group(1))], source))
            what = f"{what}. Text in quotes is words, even when it looks like a number; numbers have no quotes."
        m = re.search(r"(\w+)\(\): missing argument '(\w+)'", msg)
        if m:
            what = f"{m.group(1)}() needs a value for '{m.group(2)}', but the call doesn't give one."
            expected = f"Pass every argument the function lists, for example {m.group(1)}(16 kg)."
        m = re.search(r"must return (.+) on every path", msg)
        if m:
            what = f"Some way through this function ends without returning {m.group(1)}."
            expected = "Make sure every if has an else that also returns, or return at the end."
            wrong, right = "if (w > 1 kg) { return 1 mg; }", "if (w > 1 kg) { return 1 mg; }\nreturn 0 mg;"

    if kind == "ConstError":
        m = re.match(r"'(\w+)' is a constant", msg)
        if m:
            for n, ln in enumerate(source.split("\n"), 1):
                d = re.match(rf"(\s*)const(\s+)(?:[\w/<>]+\s+)?{re.escape(m.group(1))}\b", ln)
                if d:
                    s = len(d.group(1)) + 1
                    fixes.append(_fix(f"Make {m.group(1)} changeable (var instead of const)", [(n, s, s + 5, "var")], source))
                    break

    m = re.match(r"index (-?\d+) out of range for list of length (\d+)", msg)
    if m:
        n = int(m.group(2))
        what = (f"The code asks for position {m.group(1)}, but the list has {n} item{'s' if n != 1 else ''}"
                + (f", at positions 0 to {n - 1}." if n else ", so there is nothing to read."))

    if kind == "PHILeak" and "reaches print()" in msg:
        what = "This would print confidential patient data to the screen or a log."

    if kind == "MissingCase" and "does not cover values" in msg:
        what = f"{what}. A value in that gap would get no answer at all."

    return {"kind": kind, "line": line, "col": col, "title": title, "what": what, "why": why,
            "expected": expected, "wrong": wrong, "right": right, "hint": hint, "code": text, "fixes": fixes}


def explain_all(source: str, path: str = "program.pulse") -> list:
    """Help for every error in a program (warnings are skipped)."""
    from . import compile_source
    from .errors import CompileErrors, PulseError
    try:
        compile_source(source, path)
        return []
    except CompileErrors as ce:
        diags = [d for d in ce.diags if getattr(d, "severity", "error") == "error"]
    except PulseError as e:
        diags = [e.diag]
    return [explain(source, d.kind, d.message, d.line, d.col, d.hint, path) for d in diags]


def apply(source: str, fix: dict) -> str:
    """The source with one fix applied (edits run from the last to the first)."""
    lines = source.split("\n")
    for e in sorted(fix["edits"], key=lambda e: (e["line"], e["col"]), reverse=True):
        if 1 <= e["line"] <= len(lines):
            s = lines[e["line"] - 1]
            lines[e["line"] - 1] = s[:e["col"] - 1] + e["new"] + s[e["end"] - 1:]
        elif e["line"] == len(lines) + 1:
            lines.append(e["new"])
    return "\n".join(lines)


def text_report(items: list) -> str:
    """The terminal form of explain_all (used by `pulse explain FILE`)."""
    out = []
    for h in items:
        out.append(f"line {h['line']}: {h['title']}")
        if h["code"]:
            out.append(f"    {h['code'].strip()}")
        out.append(f"  What happened: {h['what']}")
        out.append(f"  Why Pulse stops it: {h['why']}")
        out.append(f"  What Pulse expects: {h['expected']}")
        if h["wrong"]:
            out.append("  Instead of:  " + h["wrong"].replace("\n", "\n               "))
            out.append("  write:       " + h["right"].replace("\n", "\n               "))
        for f in h["fixes"]:
            out.append(f"  Fix: {f['title']}  ->  {f['after'].strip()}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"
