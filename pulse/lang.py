"""Language intelligence for editors: go to definition, find uses, rename, outline and quick fixes.

Used by the language server (`pulse lsp`, for VS Code and other editors) and by Argon. It works
on a program that still has errors, as long as it can be parsed.

Positions are 1-based lines and columns, as in Pulse's own error messages. The checker records
what each name refers to while it checks the program (`ref_decl` on names, `ref_node` on members),
so references follow Pulse's real scoping rules instead of matching text.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from . import ast as A
from .lexer import KEYWORDS, tokenize

IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")


def norm(path: str | None) -> str | None:
    return os.path.normcase(os.path.realpath(os.path.abspath(path))) if path else None


@dataclass(frozen=True)
class Loc:
    file: str
    line: int
    col: int
    length: int

    def contains(self, line: int, col: int) -> bool:
        return self.line == line and self.col <= col <= self.col + self.length

    def as_dict(self) -> dict:
        return {"file": self.file, "line": self.line, "col": self.col, "end": self.col + self.length}


@dataclass
class Symbol:
    key: tuple
    name: str
    kind: str                 # class, field, function, method, agent, enum, enum value, protocol, type, ...
    decl: Loc | None
    container: str = ""
    detail: str = ""
    library: bool = False     # declared in a library or standard module: can't be renamed
    children: list = field(default_factory=list)


class Analysis:
    """Everything an editor needs to know about one program (a file and the files it imports)."""

    def __init__(self, source: str, path: str, lib_root: str | None = None):
        from . import compile_for_tools
        self.path = norm(path)
        self.source = source
        raw_sources: dict = {}
        self.prog, self.syms, diags = compile_for_tools(source, path, raw_sources, lib_root)
        self.texts = {self.path: source}
        for shown, text in raw_sources.items():
            self.texts.setdefault(norm(shown), text)
        self.diagnostics = []
        for d in diags:
            d.file = norm(d.file) if d.file else self.path
            self.diagnostics.append(d)
        self.symbols: dict = {}       # key -> Symbol
        self.refs: list = []          # (key, Loc)
        self._tokens: dict = {}       # file -> [Token]
        self._seen: set = set()
        if self.prog is not None and self.syms is not None:
            self._build()

    @property
    def ok(self) -> bool:
        return not any(d.severity == "error" for d in self.diagnostics)

    # ---- text helpers -------------------------------------------------------
    def text(self, file: str) -> str:
        if file not in self.texts:
            try:
                with open(file, encoding="utf-8") as fh:
                    self.texts[file] = fh.read()
            except OSError:
                self.texts[file] = ""
        return self.texts[file]

    def lines(self, file: str) -> list:
        return self.text(file).split("\n")

    def tokens(self, file: str) -> list:
        if file not in self._tokens:
            try:
                self._tokens[file] = tokenize(self.text(file))
            except Exception:  # noqa: BLE001 - a file that doesn't lex has no tokens to offer
                self._tokens[file] = []
        return self._tokens[file]

    def file_of(self, node) -> str:
        f = getattr(node, "file", None)
        return norm(f) if f else self.path

    def span_at(self, file: str, line: int, col: int, name: str) -> Loc | None:
        """The exact place of `name` written at (or just after) line:col."""
        lines = self.lines(file)
        if not 1 <= line <= len(lines):
            return None
        text = lines[line - 1]
        i = max(col - 1, 0)
        if text[i:i + 1] == "$":
            i += 1
        if text[i:i + len(name)] == name and not _word_char(text, i + len(name)) and not _word_char(text, i - 1):
            return Loc(file, line, i + 1, len(name))
        m = re.compile(r"(?<![A-Za-z_0-9])" + re.escape(name) + r"(?![A-Za-z_0-9])").search(text, i)
        return Loc(file, line, m.start() + 1, len(name)) if m else None

    def decl_span(self, file: str, line: int, col: int, name: str, loop: bool = False) -> Loc | None:
        """Where a declaration writes its name: the first `name` token at or after line:col."""
        toks = self.tokens(file)
        start = next((i for i, t in enumerate(toks) if (t.line, t.col) >= (line, col)), None)
        if start is None:
            return None
        found = []
        for i in range(start, min(start + 60, len(toks))):
            t = toks[i]
            if t.kind in ("IDENT", "KEYWORD") and t.value == name:
                found.append(i)
                if not loop:
                    break
            if t.kind == "SYMBOL" and t.value == "{" and found:
                break
        if not found:
            return None
        pick = found[0]
        if loop:            # foreach ($xs as $x) / for (x in xs) / for (T x : xs)
            for i in found:
                prev = toks[i - 1].value if i > 0 else None
                nxt = toks[i + 1].value if i + 1 < len(toks) else None
                if prev in ("as", "=>") or nxt in ("in", ":", "=>"):
                    pick = i
                    break
        t = toks[pick]
        return self.span_at(file, t.line, t.col, name)

    # ---- building the index ---------------------------------------------------
    def _add_symbol(self, key, name, kind, loc, container="", detail="", library=False) -> Symbol:
        sym = self.symbols.get(key)
        if sym is None:
            sym = self.symbols[key] = Symbol(key, name, kind, loc, container, detail, library)
        if loc is not None:
            self._add_ref(key, loc)
        return sym

    def _add_ref(self, key, loc: Loc | None) -> None:
        if loc is None or (key, loc) in self._seen:
            return
        self._seen.add((key, loc))
        self.refs.append((key, loc))

    @staticmethod
    def node_key(node, name: str | None = None, file: str | None = None) -> tuple:
        return ("node", file, node.line, node.col, name if name is not None else node.name)

    def _key(self, node, name=None) -> tuple:
        return self.node_key(node, name, self.file_of(node))

    def _build(self) -> None:
        syms = self.syms
        self.globals: dict = {}       # name -> key of a top-level declaration
        for item in self.prog.items:
            if getattr(item, "builtin", False):
                continue
            self._declare_item(item)
        for (f, line, col, name) in syms.local_decls:
            file = norm(f) if f else self.path
            key = ("node", file, line, col, name)
            if key not in self.symbols:
                loop = self._is_loop_at(file, line, col)
                self._add_symbol(key, name, "variable", self.decl_span(file, line, col, name, loop=loop))
        for item in self.prog.items:
            if getattr(item, "builtin", False):
                continue
            self._walk(item)

    def _is_loop_at(self, file, line, col) -> bool:
        toks = self.tokens(file)
        t = next((t for t in toks if (t.line, t.col) >= (line, col)), None)
        return t is not None and t.value in ("for", "foreach")

    def _lib(self, node) -> bool:
        return bool(getattr(node, "library", None) or getattr(node, "stdlib", None))

    def _declare_item(self, item) -> None:
        file, lib = self.file_of(item), self._lib(item)
        name = getattr(item, "name", None)
        if isinstance(item, A.ClassDecl):
            key = self._key(item)
            self.globals[name] = key
            cls = self._add_symbol(key, name, "class", self.decl_span(file, item.line, item.col, name), library=lib)
            for fd in item.fields:
                fk = self._key(fd)
                kind = "confidential field" if fd.confidential else "field"
                cls.children.append(self._add_symbol(fk, fd.name, kind, self.decl_span(file, fd.line, fd.col, fd.name),
                                                     name, str(fd.type), lib))
            for m in item.methods:
                cls.children.append(self._declare_action(m, "method", name, lib))
        elif isinstance(item, A.AgentDecl):
            key = self._key(item)
            self.globals[name] = key
            ag = self._add_symbol(key, name, "agent", self.decl_span(file, item.line, item.col, name), library=lib)
            for m in item.methods:
                ag.children.append(self._declare_action(m, "agent function", name, lib))
            for c in list(item.constraints) + list(item.reviews):
                kind = "review" if c in item.reviews else "constraint"
                ck = self._key(c)
                ag.children.append(self._add_symbol(ck, c.name, kind, self.decl_span(file, c.line, c.col, c.name),
                                                    name, library=lib))
                for p in [c.param] + list(c.context):
                    self._declare_param(p, lib)
        elif isinstance(item, A.ActionDecl):
            self.globals[name] = self._key(item)
            self._declare_action(item, "function", "", lib)
        elif isinstance(item, A.ProtocolDecl):
            key = self._key(item)
            self.globals[name] = key
            pr = self._add_symbol(key, name, "protocol", self.decl_span(file, item.line, item.col, name), library=lib)
            for m in item.methods:
                pr.children.append(self._declare_action(m, "protocol function", name, lib))
        elif isinstance(item, A.EnumDecl):
            key = self._key(item)
            self.globals[name] = key
            en = self._add_symbol(key, name, "enum", self.decl_span(file, item.line, item.col, name), library=lib)
            for v in item.values:
                en.children.append(self._add_symbol(("enumval", name, v), v, "enum value",
                                                    self.decl_span(file, item.line, item.col + len(name), v),
                                                    name, library=lib))
        elif isinstance(item, A.TypeDecl):
            key = self._key(item)
            self.globals[name] = key
            self._add_symbol(key, name, "type", self.decl_span(file, item.line, item.col, name),
                             detail=str(item.base), library=lib)
        elif isinstance(item, A.DepartmentDecl):
            key = ("enumval", "Department", name)
            self.globals[name] = key
            self._add_symbol(key, name, "department", self.decl_span(file, item.line, item.col, name), library=lib)
        elif isinstance(item, A.OnDecl):
            self._add_symbol(("event", item.event), item.event, "event",
                             self.decl_span(file, item.line, item.col, item.event), library=lib)
            for p in item.params:
                self._declare_param(p, lib)
        elif isinstance(item, A.TestDecl):
            self._add_symbol(self._key(item, item.name), item.name, "test", None)
            sym = self.symbols[self._key(item, item.name)]
            sym.decl = Loc(file, item.line, item.col, 4)

    def _declare_action(self, m, kind, container, lib) -> Symbol:
        file = self.file_of(m)
        sym = self._add_symbol(self._key(m), m.name, kind, self.decl_span(file, m.line, m.col, m.name), container,
                               _sig(m), lib)
        for p in m.params:
            self._declare_param(p, lib)
        return sym

    def _declare_param(self, p, lib) -> None:
        file = self.file_of(p)
        self._add_symbol(self._key(p), p.name, "parameter", self.span_at(file, p.line, p.col, p.name)
                         or self.decl_span(file, p.line, p.col, p.name), detail=str(p.type), library=lib)

    def _global_key(self, name: str):
        return self.globals.get(name)

    def _walk(self, node) -> None:
        if isinstance(node, list):
            for x in node:
                self._walk(x)
            return
        if isinstance(node, tuple):
            for x in node:
                self._walk(x)
            return
        if not isinstance(node, A.Node):
            return
        file = self.file_of(node)
        if isinstance(node, A.Name):
            ref = getattr(node, "ref_decl", None)
            if ref is not None:
                key = ("node", norm(ref[0]) if ref[0] else self.path, ref[1], ref[2], ref[3])
                self._add_ref(key, self.span_at(file, node.line, node.col, node.name))
            else:
                key = self._global_key(node.name) or self._enum_value_key(node.name)
                if key is not None:
                    self._add_ref(key, self.span_at(file, node.line, node.col, node.name))
        elif isinstance(node, A.Member):
            target = getattr(node, "ref_node", None)
            if target is not None:
                self._add_ref(self._key(target), self.span_at(file, node.line, node.col, node.name))
            elif isinstance(node.obj, A.Name) and getattr(node.obj, "ref_decl", None) is None:
                owner = node.obj.name
                if owner in self.syms.enums:
                    self._add_ref(("enumval", owner, node.name), self.span_at(file, node.line, node.col, node.name))
        elif isinstance(node, A.TypeRef):
            if node.kind in ("name", "generic") and node.name:
                key = self._global_key(node.name)
                if key is not None:
                    self._add_ref(key, self.span_at(file, node.line, node.col, node.name))
        elif isinstance(node, A.Emit):
            self._add_ref(("event", node.event), self.decl_span(file, node.line, node.col, node.event))
        if isinstance(node, A.Call) and node.kwargs:
            self._named_args(node, file)
        for k, v in vars(node).items():
            if k in ("file", "ref_decl", "ref_node", "ref_params", "library", "stdlib", "builtin", "unit_hint",
                     "enum_value"):
                continue
            self._walk(v)

    def _enum_value_key(self, name: str):
        """A bare enum value, as written in `case emergency ->`."""
        owners = [e for e, et in self.syms.enums.items() if name in getattr(et, "values", ())]
        return ("enumval", owners[0], name) if len(owners) == 1 else None

    def _named_args(self, call: A.Call, file: str) -> None:
        params = getattr(call, "ref_params", None)
        targets = {}
        if params:
            targets = {p.name: self._key(p) for p in params}
        elif isinstance(call.func, A.Name) and getattr(call.func, "ref_decl", None) is None:
            n = call.func.name
            if n in self.syms.classes and not getattr(self.syms.classes[n].decl, "builtin", False):
                targets = {fn: self._key(fi.decl) for fn, fi in self.syms.classes[n].fields.items()}
            elif n in self.syms.functions:
                targets = {p.name: self._key(p) for p in self.syms.functions[n].decl.params}
        if not targets:
            return
        toks = self.tokens(file)
        i = next((j for j, t in enumerate(toks) if (t.line, t.col) >= (call.line, call.col)), None)
        if i is None:
            return
        while i < len(toks) and not (toks[i].kind == "SYMBOL" and toks[i].value == "("):
            i += 1
        depth = 0
        for j in range(i, len(toks)):
            t = toks[j]
            if t.kind == "SYMBOL" and t.value in ("(", "[", "{"):
                depth += 1
            elif t.kind == "SYMBOL" and t.value in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1 and t.kind in ("IDENT", "KEYWORD") and t.value in call.kwargs and t.value in targets \
                    and j + 1 < len(toks) and toks[j + 1].value == ":":
                self._add_ref(targets[t.value], self.span_at(file, t.line, t.col, t.value))

    # ---- queries --------------------------------------------------------------
    def at(self, file: str, line: int, col: int):
        """(key, Loc) of the name at this position, or None."""
        file = norm(file)
        best = None
        for key, loc in self.refs:
            if loc.file == file and loc.contains(line, col):
                if best is None or loc.length < best[1].length:
                    best = (key, loc)
        return best

    def definition(self, file: str, line: int, col: int) -> Loc | None:
        hit = self.at(file, line, col)
        if hit is None:
            return None
        sym = self.symbols.get(hit[0])
        return sym.decl if sym else None

    def references(self, file: str, line: int, col: int, include_decl: bool = True) -> list:
        hit = self.at(file, line, col)
        if hit is None:
            return []
        key = hit[0]
        sym = self.symbols.get(key)
        out = [loc for k, loc in self.refs if k == key and (include_decl or sym is None or loc != sym.decl)]
        return sorted(set(out), key=lambda l: (l.file != self.path, l.file, l.line, l.col))

    def symbol_at(self, file: str, line: int, col: int) -> Symbol | None:
        hit = self.at(file, line, col)
        return self.symbols.get(hit[0]) if hit else None

    def rename(self, file: str, line: int, col: int, new_name: str) -> dict:
        """{"edits": {file: [Loc, ...]}, "name": old} or {"error": "..."}."""
        hit = self.at(file, line, col)
        if hit is None:
            return {"error": "put the cursor on a name to rename it"}
        key, _ = hit
        sym = self.symbols.get(key)
        if sym is None:
            return {"error": "this name is built into Pulse and can't be renamed"}
        if sym.library:
            return {"error": f"'{sym.name}' comes from a library; libraries can't be renamed from here"}
        if not IDENT.match(new_name or ""):
            return {"error": f"'{new_name}' is not a valid name: use letters, digits and _, starting with a letter"}
        if new_name in KEYWORDS:
            return {"error": f"'{new_name}' is a reserved word in Pulse"}
        if new_name == sym.name:
            return {"error": "that is already its name"}
        locs = [loc for k, loc in self.refs if k == key]
        edits: dict = {}
        for loc in sorted(set(locs), key=lambda l: (l.file, l.line, l.col)):
            edits.setdefault(loc.file, []).append(loc)
        # Check the result compiles no worse than before (a clash with another name, say).
        if set(edits) == {self.path}:
            new_text = apply_edits(self.source, edits[self.path], new_name)
            after = Analysis(new_text, self.path)
            before_errors = sum(d.severity == "error" for d in self.diagnostics)
            after_errors = [d for d in after.diagnostics if d.severity == "error"]
            if len(after_errors) > before_errors:
                d = after_errors[0]
                return {"error": f"renaming to '{new_name}' would cause: {d.kind} at line {d.line}: {d.message}"}
        return {"name": sym.name, "kind": sym.kind, "edits": edits}

    def outline(self, file: str | None = None) -> list:
        file = norm(file) if file else self.path
        tops = []
        child_keys = {c.key for s in self.symbols.values() for c in s.children}
        for s in self.symbols.values():
            if s.decl is None or s.decl.file != file or s.key in child_keys:
                continue
            if s.kind in ("variable", "parameter"):
                continue
            tops.append(s)
        return sorted(tops, key=lambda s: (s.decl.line, s.decl.col))

    def quick_fixes(self, diag) -> list:
        return quick_fixes(self, diag)


def _word_char(text: str, i: int) -> bool:
    return 0 <= i < len(text) and (text[i].isalnum() or text[i] == "_")


def _sig(m) -> str:
    params = ", ".join(f"{p.type} {p.name}" for p in m.params)
    ret = f" -> {m.ret}" if getattr(m, "ret", None) is not None else ""
    return f"{m.name}({params}){ret}"


def apply_edits(text: str, locs: list, new: str) -> str:
    """Replace each Loc (all in this text) with `new`."""
    lines = text.split("\n")
    for loc in sorted(locs, key=lambda l: (l.line, l.col), reverse=True):
        s = lines[loc.line - 1]
        lines[loc.line - 1] = s[:loc.col - 1] + new + s[loc.col - 1 + loc.length:]
    return "\n".join(lines)


# ---- quick fixes -----------------------------------------------------------------
@dataclass
class Fix:
    title: str
    file: str
    line: int
    col: int
    length: int
    new_text: str
    preferred: bool = False

    def as_dict(self) -> dict:
        return {"title": self.title, "file": self.file, "line": self.line, "col": self.col,
                "end": self.col + self.length, "new": self.new_text, "preferred": self.preferred}


_DID_YOU_MEAN = re.compile(r"did you mean '([^']+)'")


def quick_fixes(an: Analysis, d) -> list:
    """Edits that fix a diagnostic, built from Pulse's own hints."""
    file = norm(d.file) if d.file else an.path
    lines = an.lines(file)
    if not 1 <= d.line <= len(lines):
        return []
    text = lines[d.line - 1]
    i = max(d.col - 1, 0)
    word_m = re.compile(r"\$?[A-Za-z_][A-Za-z_0-9]*").match(text, i)
    word = word_m.group(0).lstrip("$") if word_m else None
    wcol = (word_m.start() + 1 + (1 if word_m.group(0).startswith("$") else 0)) if word_m else d.col
    fixes = []
    for src in (d.hint or "", d.message):
        m = _DID_YOU_MEAN.search(src)
        if m and word:
            fixes.append(Fix(f"Change '{word}' to '{m.group(1)}'", file, d.line, wcol, len(word), m.group(1), True))
            break
    msg = d.message
    # agents may only see de-identified data: Child c  ->  Deidentified<Child> c
    m = re.search(r"accepts raw (\w+)|takes raw (\w+)", msg)
    if d.kind == "PHILeak" and m and word == (m.group(1) or m.group(2)):
        fixes.append(Fix(f"Use Deidentified<{word}>", file, d.line, wcol, len(word), f"Deidentified<{word}>", True))
    # a confidential argument to an agent function: c  ->  c.deidentify()
    if d.kind == "PHILeak" and "passed to agent action" in msg and word:
        end = _expr_end(text, wcol - 1 + len(word))
        expr = text[wcol - 1:end]
        fixes.append(Fix(f"Pass {expr}.deidentify()", file, d.line, wcol, len(expr), expr + ".deidentify()", True))
    # confidential data reaches print(): pseudonymize it
    if d.kind == "PHILeak" and "reaches print()" in msg and word and word_m:
        start = _expr_start(text, wcol - 1)
        end = _expr_end(text, wcol - 1 + len(word))
        expr = text[start:end]
        fixes.append(Fix(f"Show pseudonymize({expr}) instead", file, d.line, start + 1, len(expr),
                         f"pseudonymize({expr})"))
    # wrong check digit: LOINC 8310-4 ... (expected 8310-5)
    m = re.search(r"\(expected ([^)]+)\)", msg)
    if d.kind == "CodeError" and m:
        q = re.compile(r"\"([^\"]*)\"").search(text, max(i - 1, 0))
        if q:
            fixes.append(Fix(f"Use {m.group(1)}", file, d.line, q.start() + 2, len(q.group(1)), m.group(1), True))
    # an ICD-10 code written as ICD-11 (or the reverse): write ICD10("J18.9")
    m = re.search(r"write (ICD1[01])\(", msg + " " + (d.hint or ""))
    if d.kind == "CodeError" and m:
        call = re.compile(r"ICD1[01](?=\s*\()").search(text[:i])
        last = None
        for last in re.finditer(r"ICD1[01](?=\s*\()", text[:i + 1]):
            pass
        call = last or call
        if call:
            fixes.append(Fix(f"Change to {m.group(1)}", file, d.line, call.start() + 1, 5, m.group(1), True))
    # an agent return without a reason
    if d.kind == "Explainability":
        end = _statement_end(text, i)
        if end is not None:
            fixes.append(Fix('Add because "..."', file, d.line, end + 1, 0, ' because "TODO: the reason"', True))
    # signoff by role: add role: "Nurse"
    m = re.search(r'add role: "([^"]+)"', msg + " " + (d.hint or ""))
    if m:
        close = _call_close(text, i)
        if close is not None:
            fixes.append(Fix(f'Add role: "{m.group(1)}"', file, d.line, close + 1, 0, f', role: "{m.group(1)}"', True))
    # a switch that forgets enum values: add the missing cases
    m = re.search(r"does not handle (.+)$", msg)
    if d.kind == "MissingCase" and m:
        enum_vals = [v.strip() for v in m.group(1).split(",") if IDENT.match(v.strip())]
        if enum_vals:
            close_line, close_col = _block_close(lines, d.line, i)
            if close_line == d.line:
                new = "".join(f"case {v} -> {{ }} " for v in enum_vals)
                fixes.append(Fix("Add the missing cases", file, close_line, close_col, 0, new, True))
            elif close_line:
                indent = re.match(r"\s*", lines[d.line - 1]).group(0) + "    "
                new = "".join(f"{indent}case {v} -> {{ }}\n" for v in enum_vals)
                fixes.append(Fix("Add the missing cases", file, close_line, 1, 0, new, True))
    return fixes


def _expr_start(text: str, j: int) -> int:
    while j > 0 and (text[j - 1].isalnum() or text[j - 1] in "_.$"):
        j -= 1
    return j


def _expr_end(text: str, j: int) -> int:
    """End of a simple expression such as `p`, `p.name`, `list[0].name`, `f(x)` starting before j."""
    depth = 0
    while j < len(text):
        c = text[j]
        if c in "([":
            depth += 1
        elif c in ")]":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and not (c.isalnum() or c in "_.$"):
            break
        j += 1
    return j


def _statement_end(text: str, i: int) -> int | None:
    j = text.find(";", i)
    if j >= 0:
        return j
    stripped = text.rstrip()
    if "//" in stripped:
        stripped = stripped[:stripped.index("//")].rstrip()
    return len(stripped) if stripped else None


def _call_close(text: str, i: int) -> int | None:
    depth = 0
    j = text.find("(", i)
    if j < 0:
        return None
    for k in range(j, len(text)):
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            depth -= 1
            if depth == 0:
                return k
    return None


def _block_close(lines: list, line: int, i: int):
    """The line of the `}` that closes the block opened on or after (line, i)."""
    depth, started = 0, False
    for ln in range(line - 1, len(lines)):
        off = i if ln == line - 1 else 0
        for k, c in enumerate(lines[ln][off:]):
            if c == "{":
                depth += 1
                started = True
            elif c == "}":
                depth -= 1
                if started and depth == 0:
                    return ln + 1, off + k + 1
    return None, None
