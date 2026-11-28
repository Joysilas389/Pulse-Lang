"""Dot completion for Argon: what can follow `something.` at the cursor.

Typing `child.` lists the fields and actions of child's class, with their types.
Typing `fluids.` (a library name) lists what the library offers. The type of the
expression before the dot comes from the last program that compiled: the checker
records every variable it declares, with its type and line.
"""
from __future__ import annotations

import os
import re

from .. import ast as A
from ..types import (AgentT, AnswerT, ClassRefT, CodeT, DateT, EnumT, InstT, ListT, MapT, NumT, ProposalT,
                     ProtoT, QueueT, SetT, TextT, TEXT, BOOL, NUMBER, NONE)

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")

# (name, parameters, returns) for the methods of built-in types. "E" is the element type,
# "K"/"V" a map's key and value type, "L" the list itself.
TEXT_METHODS = [
    ("length", None, "Number"), ("lower", "", "Text"), ("upper", "", "Text"), ("trim", "", "Text"),
    ("contains", "part", "Bool"), ("starts_with", "prefix", "Bool"), ("ends_with", "suffix", "Bool"),
    ("index_of", "part", "Number"), ("replace", "old, new", "Text"), ("split", "separator", "List<Text>"),
    ("substring", "start, end", "Text"), ("is_empty", "", "Bool"), ("matches", "pattern", "Bool"),
    ("find_all", "pattern", "List<Text>"), ("replace_all", "pattern, new", "Text"),
]
LIST_METHODS = [
    ("length", None, "Number"), ("contains", "x", "Bool"), ("append", "x", "None"), ("is_empty", "", "Bool"),
    ("first", "", "E"), ("last", "", "E"), ("index_of", "x", "Number"), ("remove_at", "index", "None"),
    ("insert", "index, x", "None"), ("sort", "", "None"), ("reverse", "", "None"), ("clear", "", "None"),
    ("slice", "start, end", "L"), ("join", "separator", "Text"), ("filter", "x -> test", "L"),
    ("map", "x -> value", "List"), ("any", "x -> test", "Bool"), ("all", "x -> test", "Bool"),
    ("count", "x -> test", "Number"), ("sort_by", "x -> key", "None"),
]
MAP_METHODS = [
    ("length", None, "Number"), ("has", "key", "Bool"), ("get", "key, default", "V"), ("put", "key, value", "None"),
    ("remove", "key", "None"), ("keys", "", "List<K>"), ("values", "", "List<V>"), ("is_empty", "", "Bool"),
]
SET_METHODS = [
    ("length", None, "Number"), ("add", "x", "None"), ("contains", "x", "Bool"), ("remove", "x", "None"),
    ("values", "", "List<E>"), ("is_empty", "", "Bool"),
]
QUEUE_METHODS = [
    ("length", None, "Number"), ("push", "x, priority: p", "None"), ("pop", "", "E"), ("peek", "", "E"),
    ("values", "", "List<E>"), ("is_empty", "", "Bool"),
]
PROPOSAL_FIELDS = [("value", "the proposed value"), ("status", "Text"), ("approved", "Bool"), ("trace", "Text"),
                   ("violations", "List<Text>"), ("conflicts", "List<Text>"), ("reviews", "List<Text>")]


def chain_before(text: str):
    """Split the expression just before a dot into [(name, called?)], or None.

    `ward.patients.first().name` gives [("ward", False), ("patients", False), ("first", True), ("name", False)].
    """
    segs = []
    i = len(text)
    while True:
        while i > 0 and text[i - 1] in " \t":
            i -= 1
        called = False
        if i > 0 and text[i - 1] == ")":
            depth, j = 0, i - 1
            while j >= 0:
                if text[j] == ")":
                    depth += 1
                elif text[j] == "(":
                    depth -= 1
                    if depth == 0:
                        break
                elif text[j] == "\n" and depth > 3:
                    return None
                j -= 1
            if j < 0:
                return None
            called, i = True, j
            while i > 0 and text[i - 1] in " \t":
                i -= 1
        m = IDENT.search(text[max(0, i - 80):i])
        if not m:
            return None
        name = m.group(0)
        i -= len(name)
        if i > 0 and text[i - 1] == "$":         # PHP style $patient
            i -= 1
        if name[0].isdigit():
            return None
        segs.insert(0, (name, called))
        k = i
        while k > 0 and text[k - 1] in " \t":
            k -= 1
        if k > 0 and text[k - 1] == "." and not (k > 1 and text[k - 2] == "."):
            i = k - 1
            continue
        if i > 0 and (text[i - 1].isdigit() or text[i - 1] == '"'):
            return None
        return segs


def sig(params, ret) -> str:
    ps = ", ".join(f"{n}: {t}" for n, t in params)
    r = "" if ret is None or ret == NONE or str(ret) == "None" else f" → {ret}"
    return f"({ps}){r}"


def item(label, kind, detail, insert=None, back=0, rank=0) -> dict:
    return {"label": label, "kind": kind, "detail": detail, "insert": insert or label, "back": back, "rank": rank}


def method_item(name, params, ret, kind="action", rank=1) -> dict:
    return item(name, kind, sig(params, ret), name + "()", 1 if params else 0, rank)


def builtin_items(table, elem=None, key=None, value=None, lst=None):
    out = []
    for name, params, ret in table:
        ret = ret.replace("List<E>", f"List<{elem}>").replace("List<K>", f"List<{key}>") \
                 .replace("List<V>", f"List<{value}>")
        ret = {"E": str(elem), "V": str(value), "L": str(lst)}.get(ret, ret)
        if params is None:
            out.append(item(name, "field", ret))
        else:
            r = "" if ret == "None" else f" → {ret}"
            out.append(item(name, "method", f"({params}){r}", name + "()", 1 if params else 0, 1))
    return out


class Completer:
    def __init__(self, prog, syms, path: str, lib_root: str | None, before: str = ""):
        self.prog, self.syms, self.path, self.lib_root = prog, syms, os.path.realpath(path), lib_root
        self.before = before

    # ---- what is the type of the chain? ---------------------------------------------
    def var_type(self, name: str, line: int):
        best = None
        for n, t, ln, f in self.syms.decls:
            if n != name or (f and os.path.realpath(f) != self.path):
                continue
            if ln <= line and (best is None or ln >= best[0]):
                best = (ln, t)
        return best[1] if best else None

    def enclosing_class(self, line: int):
        """The class or agent whose body holds the cursor: the last one declared above it."""
        names = re.findall(r"^\s*(?:\w+\s+)*?(class|agent)\s+([A-Za-z_]\w*)", self.before, re.M)
        if not names:
            return None
        what, name = names[-1]
        if what == "class" and name in self.syms.classes:
            return InstT(name)
        if what == "agent" and name in self.syms.agents:
            return AgentT(name)
        return None

    def first(self, name: str, called: bool, line: int):
        if name in ("self", "this"):
            return self.enclosing_class(line)
        if called:
            if name in self.syms.functions:
                return self.syms.functions[name].ret
            if name in self.syms.classes:
                return InstT(name)
            if name in self.syms.agents:
                return AgentT(name)
            return {"today": DATE_T, "date": DATE_T}.get(name)
        t = self.var_type(name, line)
        if t is not None:
            return t
        if name in self.syms.enums:
            return ClassRefT(name, "enum")
        if name in self.syms.agents:
            return AgentT(name)
        return None

    def member(self, t, name: str, called: bool):
        if isinstance(t, InstT):
            ci = self.syms.classes.get(t.cls)
            if ci is None:
                return None
            if name == "deidentify":
                return InstT(t.cls, deid=True)
            if not called and name in ci.fields:
                return ci.fields[name].type
            if called and name in ci.methods:
                return ci.methods[name].ret
            return None
        if isinstance(t, AgentT):
            ag = self.syms.agents.get(t.name)
            mi = ag and ag.methods.get(name)
            return ProposalT(mi.ret, mi) if mi else None
        if isinstance(t, ProtoT):
            pd = self.syms.protocols.get(t.name)
            for m in (pd.methods if pd else []):
                if m.name == name:
                    return None      # protocol return types are not resolved here
            return None
        if isinstance(t, ClassRefT) and t.what == "enum":
            return self.syms.enums.get(t.name)
        if isinstance(t, ProposalT):
            return {"value": t.inner, "status": TEXT, "trace": TEXT, "approved": BOOL,
                    "violations": ListT(TEXT), "conflicts": ListT(TEXT), "reviews": ListT(TEXT)}.get(name)
        if isinstance(t, AnswerT):
            return {"value": t.inner, "reason": TEXT}.get(name)
        if isinstance(t, DateT):
            return NUMBER if name in ("year", "month", "day") else None
        if isinstance(t, CodeT):
            return TEXT if name in ("code", "system", "display") else None
        if name == "length":
            return NUMBER
        if isinstance(t, TextT):
            if name in ("lower", "upper", "trim", "replace", "substring", "replace_all"):
                return TEXT
            if name in ("split", "find_all"):
                return ListT(TEXT)
            return BOOL if name in ("contains", "starts_with", "ends_with", "is_empty", "matches") else None
        if isinstance(t, ListT):
            if name in ("first", "last"):
                return t.elem
            if name in ("filter", "slice"):
                return t
            return TEXT if name == "join" else None
        if isinstance(t, MapT):
            if name == "get":
                return t.value
            if name in ("keys", "values"):
                return ListT(t.key if name == "keys" else t.value)
            return None
        if isinstance(t, (SetT, QueueT)):
            if name in ("pop", "peek"):
                return t.elem
            return ListT(t.elem) if name == "values" else None
        return None

    def resolve(self, segs, line: int):
        t = self.first(segs[0][0], segs[0][1], line)
        for name, called in segs[1:]:
            if t is None:
                return None
            t = self.member(t, name, called)
        return t

    # ---- what can follow the dot? ------------------------------------------------------
    def members_of(self, t, inside: bool = False) -> list:
        S = self.syms
        if isinstance(t, InstT):
            ci = S.classes.get(t.cls)
            if ci is None:
                return []
            out = []
            for f in ci.fields.values():
                if f.decl.private and not inside:
                    continue
                if t.deid and f.confidential:
                    continue
                d = str(f.type) + ("  · confidential" if f.confidential else "")
                out.append(item(f.name, "field", d))
            for m in ci.methods.values():
                if m.decl.private and not inside:
                    continue
                out.append(method_item(m.name, m.params, m.ret))
            if not t.deid:
                out.append(item("deidentify", "action", f"() → Deidentified<{t.cls}>  · removes confidential fields",
                                "deidentify()", 0, 2))
            return out
        if isinstance(t, AgentT):
            ag = S.agents.get(t.name)
            return [method_item(m.name, m.params, ProposalT(m.ret)) for m in ag.methods.values()] if ag else []
        if isinstance(t, ProtoT):
            pd = S.protocols.get(t.name)
            return [item(m.name, "action", "protocol " + t.name, m.name + "()", 1 if m.params else 0)
                    for m in (pd.methods if pd else [])]
        if isinstance(t, ClassRefT) and t.what == "enum":
            et = S.enums.get(t.name)
            return [item(v, "value", t.name) for v in (et.values if et else [])]
        if isinstance(t, ProposalT):
            return [item(n, "field", str(t.inner) if n == "value" else d) for n, d in PROPOSAL_FIELDS]
        if isinstance(t, AnswerT):
            return [item("value", "field", str(t.inner)), item("reason", "field", "Text")]
        if isinstance(t, DateT):
            return [item(n, "field", "Number") for n in ("year", "month", "day")]
        if isinstance(t, CodeT):
            return [item("code", "field", "Text"), item("system", "field", "Text"),
                    item("display", "field", "Text  · the code's name, when known")]
        if isinstance(t, TextT):
            return builtin_items(TEXT_METHODS)
        if isinstance(t, ListT):
            return builtin_items(LIST_METHODS, elem=t.elem, lst=t)
        if isinstance(t, MapT):
            return builtin_items(MAP_METHODS, key=t.key, value=t.value)
        if isinstance(t, SetT):
            return builtin_items(SET_METHODS, elem=t.elem)
        if isinstance(t, QueueT):
            return builtin_items(QUEUE_METHODS, elem=t.elem)
        if isinstance(t, NumT) and t.dims:
            return [item("to", "method", f"(unit) → the same amount in another unit, e.g. .to(mg)", "to()", 1)]
        return []


DATE_T = DateT()
_lib_cache: dict = {}


def library_file(name: str, lib_root: str | None) -> str | None:
    from .. import packages
    if lib_root:
        p = packages.library_main(lib_root, name)
        if p:
            return p
    std = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", name + ".pulse")
    return std if os.path.isfile(std) else None


def library_items(name: str, lib_root: str | None) -> list | None:
    """Everything a library offers, for `name.`; None if there is no such library."""
    path = library_file(name, lib_root)
    if not path:
        return None
    key = (path, os.path.getmtime(path))
    if key in _lib_cache:
        return _lib_cache[key]
    from .. import compile_source
    try:
        with open(path, encoding="utf-8") as fh:
            prog, syms, _ = compile_source(fh.read(), path)
    except Exception:
        return None
    here = os.path.realpath(path)

    def mine(n):
        f = getattr(n, "file", None)
        return f is None or os.path.realpath(f) == here
    out = []
    for f in syms.functions.values():
        if mine(f.decl):
            out.append(item(f.name, "function", sig(f.params, f.ret), f.name + "()", 1 if f.params else 0))
    for c in syms.classes.values():
        if mine(c.decl) and not getattr(c.decl, "builtin", False):
            out.append(item(c.name, "class", "class with " + ", ".join(c.fields) if c.fields else "class",
                            c.name + "()", 1 if c.fields else 0, 1))
    for it in prog.items:
        if isinstance(it, A.EnumDecl) and mine(it):
            out.append(item(it.name, "enum", " | ".join(it.values), rank=2))
        if isinstance(it, A.TypeDecl) and mine(it) and it.name in syms.nominals:
            out.append(item(it.name, "type", syms.nominals[it.name].describe(), rank=2))
    _lib_cache.clear()
    _lib_cache[key] = out
    return out


def complete(compiled, path: str, content: str, offset: int, lib_root: str | None) -> dict:
    """Return {"items": [...], "start": offset where the typed part starts, "lib": name or None}."""
    before = content[:offset]
    m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", before)
    partial = m.group(0) if m else ""
    start = offset - len(partial)
    if start == 0 or before[start - 1] != ".":
        return {"items": [], "start": start}
    line_text = before[before.rfind("\n") + 1:start]
    if "//" in line_text or line_text.count('"') % 2 == 1:
        return {"items": [], "start": start}
    segs = chain_before(before[:start - 1])
    if not segs:
        return {"items": [], "start": start}
    line = before.count("\n") + 1
    items = None
    t = None
    if compiled is not None:
        prog, syms = compiled
        c = Completer(prog, syms, path, lib_root, before)
        t = c.resolve(segs, line)
        if t is not None:
            items = c.members_of(t, inside=segs[0][0] in ("self", "this"))
    if items is None and len(segs) == 1 and not segs[0][1]:
        libs = library_items(segs[0][0], lib_root)
        if libs is not None:
            name = segs[0][0]
            imported = re.search(r"^\s*import\s+" + re.escape(name) + r"\s*;", content, re.M) is not None
            # accepting replaces `fluids.` with the function name: imports are flat in Pulse
            prefix_start = start - 1 - len(name)
            return {"items": rank(libs, partial), "start": prefix_start, "lib": name, "imported": imported,
                    "type": f"library {name}"}
    return {"items": rank(items or [], partial), "start": start, "type": str(t) if t is not None else None}


def rank(items: list, partial: str) -> list:
    p = partial.lower()
    out = [i for i in items if i["label"].lower().startswith(p)] if p else list(items)
    out.sort(key=lambda i: (i["rank"], i["label"].lower()))
    return out


# ---- hover: what is the word at the cursor? ------------------------------------------------------
def _phi_class(syms, t) -> bool:
    name = getattr(t, "cls", None)
    ci = syms.classes.get(name) if name else None
    return bool(ci and ci.has_phi and not getattr(t, "deid", False))


def _type_text(t) -> str:
    return t.describe() if hasattr(t, "describe") else str(t)


def hover(compiled, path: str, content: str, offset: int, lib_root: str | None = None) -> dict:
    """{"text": what the word at `offset` is (type, units, confidential?), or None}."""
    from ..units import UNITS, format_units, is_unit
    offset = max(0, min(offset, len(content)))
    a = offset
    while a > 0 and (content[a - 1].isalnum() or content[a - 1] == "_"):
        a -= 1
    b = offset
    while b < len(content) and (content[b].isalnum() or content[b] == "_"):
        b += 1
    word = content[a:b]
    if not word or word[0].isdigit():
        return {"text": None}
    before = content[:a]
    line_text = before[before.rfind("\n") + 1:]
    if "//" in line_text or line_text.count('"') % 2 == 1 or line_text.count("'") % 2 == 1:
        return {"text": None}
    line = before.count("\n") + 1
    called = content[b:].lstrip().startswith("(")
    # a unit after a number: 250 mg
    if is_unit(word) and re.search(r"[0-9.)]\s*$", before):
        scale, dims = UNITS[word]
        from ..units import dim_name, dims_of
        what = dim_name(dims_of({word: 1})) or "a ratio"
        return {"text": f"{word}: a unit of {what}; Pulse converts it to any other unit of {what} for you"}
    if compiled is None:
        return {"text": None}
    prog, syms = compiled
    c = Completer(prog, syms, path, lib_root, before)
    segs = []
    if before.endswith("."):
        segs = chain_before(before[:-1]) or []
        if not segs:
            return {"text": None}
    segs = segs + [(word, called)]
    S = syms
    if len(segs) == 1:
        if word in S.functions:
            mi = S.functions[word]
            doc = getattr(mi.decl, "doc", None)
            return {"text": f"function {word}{sig(mi.params, mi.ret)}" + (f"\n{doc}" if doc else "")}
        if word in S.classes and not c.var_type(word, line):
            ci = S.classes[word]
            fields = ", ".join(("confidential " if fi.confidential else "") + f"{n}: {fi.type}" for n, fi in ci.fields.items())
            doc = getattr(ci.decl, "doc", None)
            note = "\nholds confidential patient data: printing or sending it needs declassify()" if ci.has_phi else ""
            return {"text": f"class {word}({fields}){note}" + (f"\n{doc}" if doc else "")}
        if word in S.enums and not c.var_type(word, line):
            return {"text": f"enum {word}: " + ", ".join(S.enums[word].values)}
    t = c.resolve(segs, line)
    if t is None:
        return {"text": None}
    kind = "function result" if called else ("field" if len(segs) > 1 else "variable")
    text = f"{word}: {_type_text(t)}  ({kind})"
    tainted = False
    if len(segs) == 1 and not called:
        best = None
        for n, _t, ln, f in S.decls:
            if n == word and ln <= line and (not f or os.path.realpath(f) == c.path):
                if best is None or ln >= best[0]:
                    best = (ln, f)
        if best is not None and (word, best[0], best[1]) in S.tainted:
            tainted = True
    if len(segs) > 1:
        owner = c.resolve(segs[:-1], line)
        oname = getattr(owner, "cls", None)
        ci = S.classes.get(oname) if oname else None
        if ci and word in ci.fields and ci.fields[word].confidential:
            tainted = True
    if tainted:
        text += "\nconfidential patient data: it cannot be printed, saved to a file or sent without declassify()"
    elif _phi_class(S, t):
        text += "\na record with confidential fields: print .deidentify() or single plain fields instead"
    return {"text": text, "type": str(t)}
