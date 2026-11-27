"""Pulse: a prototype domain-specific language for clinical software and medical AI agents."""
from __future__ import annotations

from .checker import check
from .errors import CompileErrors, Diagnostic, PulseError
from .interpreter import Interpreter
from .parser import parse

__version__ = "0.1.0"


def compile_source(src: str):
    """Parse and verify. Returns (program, symbols, warnings); raises CompileErrors on failure."""
    try:
        prog = parse(src)
    except PulseError as e:
        raise CompileErrors([e.diag])
    diags, syms = check(prog)
    errors = [d for d in diags if d.severity == "error"]
    warnings = [d for d in diags if d.severity == "warning"]
    if errors:
        raise CompileErrors(sorted(errors, key=lambda d: (d.line, d.col)) + warnings)
    return prog, syms, warnings


def run_source(src: str, out=print):
    prog, syms, warnings = compile_source(src)
    Interpreter(syms, out).run(prog)
    return warnings
