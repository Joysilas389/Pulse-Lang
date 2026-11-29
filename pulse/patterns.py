"""Rules for regular expressions that both engines apply the same way, so a pattern means the
same thing (or fails with the same message) on the Python interpreter and the Rust engine."""
from __future__ import annotations

import re

MAX_COUNT = 1000
_COUNT = re.compile(r"\{(\d+)(,(\d*))?\}")


def pattern_problem(pat: str) -> str | None:
    """Why `pat` is not allowed, or None. Checks only what the two regex libraries disagree on:
    a '{' must start a count such as {2} or {1,3}, and counts stop at 1000."""
    i, in_class = 0, False
    while i < len(pat):
        c = pat[i]
        if c == "\\":
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
        elif c == "[":
            in_class = True
            if pat[i + 1:i + 2] == "]":
                i += 1
        elif c == "{":
            m = _COUNT.match(pat, i)
            if not m:
                return "a { must start a count like {2} or {1,3}; write \\{ for a brace itself"
            lo = int(m.group(1))
            hi = int(m.group(3)) if m.group(3) else lo
            if lo > MAX_COUNT or hi > MAX_COUNT:
                return f"counts above {MAX_COUNT} are not allowed"
            if m.group(3) and hi < lo:
                return f"in {m.group(0)} the second number must not be smaller than the first"
            i = m.end()
            continue
        i += 1
    return None


def bad_message(pat: str, why: str | None = None) -> str:
    return f"'{pat}' is not a valid pattern: " + (why or "check the brackets and special characters")


def replacement_problem(repl: str, groups: int) -> str | None:
    """$N in a replacement must name a group the pattern has."""
    for m in re.finditer(r"\$\$|\$(\d+)", repl):
        if m.group(1) is None:
            continue
        n = int(m.group(1))
        if n > groups:
            return (f"bad replacement '{repl}': the pattern has {groups} group{'s' if groups != 1 else ''}, "
                    f"so there is no ${n}")
    return None
