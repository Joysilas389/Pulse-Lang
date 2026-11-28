"""pulse fmt: tidy the layout of Pulse code without changing what it means.

What it changes: indentation (4 spaces per level of { [ ( ), trailing spaces, tabs in
indentation, runs of blank lines (at most one), the newline at the end of the file.
What it never changes: anything inside strings or comments, the order or spelling of any
token. Before writing, it checks that the tidied file has exactly the same tokens as the
original; if not, it leaves the file alone.
"""
from __future__ import annotations

from .lexer import tokenize

OPEN, CLOSE = "{[(", "}])"


def _scan(line: str, state: dict) -> tuple[int, int]:
    """Bracket depth change of one line and how many closers it starts with (outside strings and
    comments). `state` carries multi-line single-quoted strings and block comments."""
    delta, leading, seen_code = 0, 0, False
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if state["block"]:
            if line.startswith("*/", i):
                state["block"] = False
                i += 2
                continue
            i += 1
            continue
        if state["squote"]:
            if c == "\\" and i + 1 < n:
                i += 2
                continue
            if c == "'":
                state["squote"] = False
            i += 1
            continue
        if line.startswith("//", i):
            break
        if line.startswith("/*", i):
            state["block"] = True
            i += 2
            continue
        if c == "'":
            state["squote"] = True
            seen_code = True
            i += 1
            continue
        if c == '"':
            i += 1
            while i < n and line[i] != '"':
                i += 2 if line[i] == "\\" else 1
            i += 1
            seen_code = True
            continue
        if c in OPEN:
            delta += 1
        elif c in CLOSE:
            delta -= 1
            if not seen_code:
                leading += 1
        if not c.isspace() and c not in CLOSE:
            seen_code = True
        i += 1
    return delta, leading


def _ends_statement(code: str) -> bool:
    s = code.split("//")[0].rstrip() if "//" in code and '"' not in code and "'" not in code else code.rstrip()
    return not s or s[-1] in ";{}" or s.startswith("//") or s.startswith("*") or s.startswith("/*")


def format_source(src: str) -> str:
    lines = src.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    state = {"block": False, "squote": False}
    depth = 0
    opened: list[int] = []
    stmt_depth = 0
    blank = 0
    stmt_orig = stmt_new = 0      # indentation of the line that started the current statement
    continuing = False
    for raw in lines:
        inside = state["block"] or state["squote"]
        expanded = raw.expandtabs(4) if not inside else raw
        body = expanded.strip()
        if inside:
            out.append(raw.rstrip() if state["block"] else raw)   # keep strings exactly
            _scan(raw, state)
            blank = 0
            continue
        if not body:
            blank += 1
            continue
        if blank and out:
            out.append("")
        blank = 0
        orig = len(expanded) - len(expanded.lstrip())
        delta, leading = _scan(body, state)
        # one level per line that opens brackets, however many it opens: f([ ... ]) indents once
        here = max(depth - leading, 0)
        level = sum(1 for e in opened if e <= here)
        if continuing and orig > stmt_orig:
            indent = max(stmt_new + orig - stmt_orig, level * 4)   # keep the writer's alignment
        else:
            indent = level * 4
            stmt_orig, stmt_new = orig, indent
        out.append(" " * indent + body)
        after = max(depth + delta, 0)
        opened = [e for e in opened if e <= after]
        if not continuing:
            stmt_depth = here
        if after > stmt_depth and not any(stmt_depth < e <= after for e in opened):
            opened.append(after)
        depth = after
        continuing = not _ends_statement(body)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + "\n"


def same_tokens(a: str, b: str) -> bool:
    ta, tb = tokenize(a), tokenize(b)
    return [(t.kind, t.value) for t in ta] == [(t.kind, t.value) for t in tb]
