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

    def render(self, source: str | None, filename: str = "<input>") -> str:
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

    def __init__(self, kind: str, message: str, line: int = 0, col: int = 0, hint: str | None = None):
        super().__init__(message)
        self.diag = Diagnostic(kind, message, line, col, hint)


class CompileErrors(Exception):
    """Raised when static verification finds one or more errors."""

    def __init__(self, diags: list[Diagnostic]):
        super().__init__(f"{len(diags)} error(s)")
        self.diags = diags
