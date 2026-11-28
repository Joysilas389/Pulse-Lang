"""Medical natural-language tools built into Pulse.

* `extract(text, as: Class)`: read measurements such as "T 38.9C", "HR 140", "SpO2 91%" or
  "BP 90/60" out of a clinical note into an object, with units.
* `mentions(text, "fever")`: "present", "absent" ("no fever", "denies cough") or "not mentioned".
* `redact(text)`: remove names, phone numbers, emails, dates and record numbers from free text.

These are deterministic rules, so they behave the same every time and can be audited. They are
not perfect: they cover the common ways notes are written, and anything they miss stays in
the text. For harder notes, an agent can `consult(..., expect: Class)` and let Claude do the
reading; the result is still checked field by field.
"""
from __future__ import annotations

import re

NUM = r"(\d+(?:\.\d+)?)"

# field name -> list of (regex, unit text or None for the regex's own unit group)
# Each regex has the number as group 1 and, optionally, a unit as group 2.
_MEASURES: dict[str, list] = {
    "temperature": [rf"\b(?:t|temp|temperature)\b[\s:=]*(?:of\s+)?{NUM}\s*(°?\s?[cf]|deg\s?[cf]|celsius|fahrenheit)?\b"],
    "heart_rate": [rf"\b(?:hr|heart\s+rate|pulse|p)\b[\s:=]*(?:of\s+)?{NUM}\s*(bpm|/min|beats/min)?"],
    "resp_rate": [rf"\b(?:rr|resp(?:iratory)?(?:\s+rate)?|resps)\b[\s:=]*(?:of\s+)?{NUM}\s*(/min|breaths/min|bpm)?"],
    "spo2": [rf"\b(?:spo2|sp02|sats?|o2\s+sats?|oxygen\s+saturation|saturation)\b[\s:=]*(?:of\s+)?{NUM}\s*(%)?"],
    "weight": [rf"\b(?:wt|weight|weighs|weighing)\b[\s:=]*(?:of\s+)?{NUM}\s*(kg|g|lb|lbs)\b"],
    "height": [rf"\b(?:ht|height|length)\b[\s:=]*(?:of\s+)?{NUM}\s*(cm|m)\b"],
    "glucose": [rf"\b(?:rbs|fbs|glucose|blood\s+sugar|bg)\b[\s:=]*(?:of\s+)?{NUM}\s*(mmol/l|mg/dl)?"],
    "age": [rf"\b{NUM}\s*(?:-|\s)?(?:year|yr)s?(?:\s|-)?old\b", rf"\b{NUM}\s*(?:yo|y/o|yrs?)\b",
            rf"\baged?\s+{NUM}\b"],
    "age_months": [rf"\b{NUM}\s*(?:-|\s)?(?:month|mo)s?(?:\s|-)?old\b", rf"\b{NUM}\s*(?:mo|mos|months?)\b"],
}
_BP = re.compile(r"\b(?:bp|blood\s+pressure)\b[\s:=]*(?:of\s+)?(\d{2,3})\s*/\s*(\d{2,3})", re.I)

ALIASES = {"pulse": "heart_rate", "respiratory_rate": "resp_rate", "systolic_bp": "systolic",
           "diastolic_bp": "diastolic", "oxygen_saturation": "spo2", "sats": "spo2"}
KNOWN_FIELDS = set(_MEASURES) | {"systolic", "diastolic"} | set(ALIASES)

_UNIT_TEXT = {"c": "degC", "°c": "degC", "° c": "degC", "degc": "degC", "deg c": "degC", "celsius": "degC",
              "f": "degF", "°f": "degF", "° f": "degF", "degf": "degF", "deg f": "degF", "fahrenheit": "degF",
              "bpm": "bpm", "/min": "bpm", "beats/min": "bpm", "breaths/min": "bpm", "%": "percent",
              "kg": "kg", "g": "g", "lb": "lb", "lbs": "lb", "cm": "cm", "m": "m",
              "mmol/l": "mmol/L", "mg/dl": "mg/dL"}


def measurement(text: str, field: str) -> str | None:
    """The first value for `field` in the text, as Pulse text like '38.9 degC', or None."""
    key = ALIASES.get(field, field)
    if key in ("systolic", "diastolic"):
        m = _BP.search(text)
        if not m:
            return None
        return f"{m.group(1 if key == 'systolic' else 2)} mmHg"
    for pattern in _MEASURES.get(key, []):
        m = re.search(pattern, text, re.I)
        if not m:
            continue
        value = float(m.group(1))
        unit = (m.group(2) or "").strip().lower() if m.lastindex and m.lastindex >= 2 else ""
        unit = _UNIT_TEXT.get(unit, unit)
        if unit == "degF" or (key == "temperature" and not unit and value > 45):
            return f"{round((value - 32) * 5 / 9, 2)} degC"
        if unit == "lb":
            return f"{round(value * 0.45359237, 3)} kg"
        if unit == "mg/dL" and key == "glucose":
            return f"{round(value / 18.016, 2)} mmol/L"
        if key in ("age", "age_months"):
            return f"{value:g}"
        return f"{value:g} {unit}".strip()
    return None


# ---- negation (a small NegEx) -----------------------------------------------------
_NEG_BEFORE = r"(?:no|not|denies|denied|deny|without|negative\s+for|absence\s+of|free\s+of|ruled\s+out|" \
              r"rules\s+out|r/o|nil|never|resolved)"
_NEG_AFTER = r"(?:absent|denied|ruled\s+out|not\s+present|negative|resolved)"
_SPLIT = re.compile(r"[.;\n]|\bbut\b|\bhowever\b|\bexcept\b", re.I)


def mentions(text: str, term: str) -> str:
    """'present', 'absent' or 'not mentioned' for a finding in free text."""
    t = re.escape(term.strip()).replace(r"\ ", r"\s+")
    found = False
    for sentence in _SPLIT.split(text):
        for m in re.finditer(rf"\b{t}\b", sentence, re.I):
            found = True
            before = sentence[:m.start()]
            after = sentence[m.end():]
            # a negation word up to 5 words before (allowing lists: "no cough, fever or rash")
            if re.search(rf"\b{_NEG_BEFORE}\b(?:[\s,/]+(?:or|nor|and)?[\s,]*[\w-]+){{0,5}}[\s,/]*$", before, re.I):
                continue
            if re.match(rf"^\s*(?:is|was|are|were)?\s*{_NEG_AFTER}\b", after, re.I):
                continue
            return "present"
    return "absent" if found else "not mentioned"


# ---- redaction -----------------------------------------------------------------
_TITLES = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Master|Madam|Nurse|Sister|Auntie|Uncle|Baby|Mother|Father)"
_PATTERNS = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("PHONE", re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:(?:\(\d{2,4}\)|\d{2,4})[\s-]?){2,4}\d{3,4}\b")),
    ("DATE", re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|"
                        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{2,4}\b|"
                        r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4}\b", re.I)),
    ("ID", re.compile(r"\b(?:MRN|NHIS|ID|Folder|Hosp(?:ital)?\s*(?:No|Number))\s*(?:no\.?|number|#)?\s*[:#]?\s*[A-Z0-9-]{3,}\b", re.I)),
    ("ID", re.compile(r"\b[A-Z]{2,6}-\d{3,}\b")),
    ("NAME", re.compile(rf"\b{_TITLES}\.?\s+[A-Z][a-z]+(?:[\s-][A-Z][a-z]+)?")),
    ("NAME", re.compile(r"\b(?:named|called|name\s+is|patient\s+is)\s+[A-Z][a-z]+(?:\s[A-Z][a-z]+)?")),
]


def redact(text: str, names: list | None = None) -> tuple[str, dict]:
    """Free text with identifying details replaced by [NAME], [PHONE], ...; plus counts."""
    counts: dict = {}
    out = text
    for name in names or []:
        for part in [name] + [p for p in str(name).split() if len(p) > 2]:
            pat = re.compile(rf"\b{re.escape(part)}\b", re.I)
            out, k = pat.subn("[NAME]", out)
            if k:
                counts["NAME"] = counts.get("NAME", 0) + k
    for label, pat in _PATTERNS:
        def repl(m, label=label):
            if label == "NAME" and not m.group(0)[0].isupper() and " " in m.group(0):
                keep = m.group(0).split()[0]          # "named Kofi" -> "named [NAME]"
                return f"{keep} [NAME]"
            if label == "NAME" and re.match(r"(?:named|called|name\s+is|patient\s+is)", m.group(0), re.I):
                return re.sub(r"\s+[A-Z][a-z]+(?:\s[A-Z][a-z]+)?$", " [NAME]", m.group(0))
            return f"[{label}]"
        out, k = pat.subn(repl, out)
        if k:
            counts[label] = counts.get(label, 0) + k
    return out, counts
