"""Diagnostics shared by every stage of the Pulse toolchain."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Diagnostic:
    kind: str          # e.g. "UnitError", "PHILeak", "SafetyCage"
    message: str
    line: int
    col: int
    hint: str | None = None
    severity: str = "error"   # "error" or "warning"
    file: str | None = None   # set when the node came from an imported file

    def render(self, source: str | None, filename: str = "<input>", sources: dict | None = None) -> str:
        if self.file and sources is not None and self.file in sources:
            filename, source = self.file, sources[self.file]
        head = f"{filename}:{self.line}:{self.col}: {self.severity} [{self.kind}] {self.message}"
        out = [head]
        if source is not None and self.line > 0:
            lines = source.splitlines()
            if 0 < self.line <= len(lines):
                text = lines[self.line - 1]
                out.append(f"    {self.line:>3} | {text}")
                out.append("        | " + " " * max(self.col - 1, 0) + "^")
        if self.hint:
            out.append(f"        = hint: {self.hint}")
        return "\n".join(out)


class PulseError(Exception):
    """A single fatal error (lexing, parsing, or runtime)."""

    def __init__(self, kind: str, message: str, line: int = 0, col: int = 0, hint: str | None = None,
                 file: str | None = None):
        super().__init__(message)
        self.diag = Diagnostic(kind, message, line, col, hint, file=file)


class CompileErrors(Exception):
    """Raised when static verification finds one or more errors."""

    def __init__(self, diags: list[Diagnostic]):
        super().__init__(f"{len(diags)} error(s)")
        self.diags = diags


def did_you_mean(name: str, candidates) -> str | None:
    """A 'did you mean ...?' hint for a misspelt name, or None."""
    import difflib
    pool = list(dict.fromkeys(candidates))
    for c in pool:   # plurals and capitalisation first: "mgs" -> "mg", "ml" -> "mL"
        if name.lower() in (c.lower(), c.lower() + "s", c.lower() + "es"):
            return f"did you mean '{c}'?"
    match = difflib.get_close_matches(name, pool, n=1, cutoff=0.6)
    if not match:
        lowered = {c.lower(): c for c in pool}
        if name.lower() in lowered:
            match = [lowered[name.lower()]]
    return f"did you mean '{match[0]}'?" if match else None
