"""pulse repl: try Pulse one line at a time.

Every line you type is checked like a whole program (units, patient data, the safety cage),
so the REPL refuses exactly what `pulse run` refuses. A bare expression is printed. Each
accepted line is kept; the session is run again from the start each time and only the new
output is shown, so earlier lines' variables, functions and classes stay available.
"""
from __future__ import annotations

import os
import sys

from . import __version__, compile_source
from .errors import CompileErrors, PulseError
from .interpreter import Interpreter

HELP = """Type Pulse code; a line without ';' is printed (e.g.  12 mg + 0.5 g).
Code with open brackets continues on the next line.
  :help    this help          :show   the code kept so far
  :reset   start again        :quit   leave (or Ctrl-D)
Every line is checked like a whole program: units, patient data and the safety cage."""


def depth(text: str) -> int:
    d, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c in "\"'":
            q = c
            i += 1
            while i < n and text[i] != q:
                i += 2 if text[i] == "\\" else 1
        elif c in "{[(":
            d += 1
        elif c in "}])":
            d -= 1
        i += 1
    return d


def as_code(entry: str) -> str:
    s = entry.strip()
    if s.endswith(";") or s.endswith("}") or s.startswith(("import ", "//")):
        return s
    return f"echo {s};"


class Session:
    def __init__(self, folder: str):
        self.kept: list[str] = []
        self.shown = 0
        self.path = os.path.join(folder, "repl.pulse")

    def source(self, extra: list[str]) -> str:
        return "\n".join(self.kept + extra) + "\n"

    def submit(self, entry: str) -> tuple[list[str], str | None]:
        """Run the session with this entry. Returns (new output lines, error text or None)."""
        code = as_code(entry)
        src = self.source([code])
        sources: dict = {}
        try:
            prog, syms, _ = compile_source(src, self.path, sources)
        except CompileErrors as ce:
            errs = [d for d in ce.diags if d.severity == "error"]
            return [], "\n".join(d.render(src, self.path, sources) for d in errs)
        except PulseError as e:
            return [], e.diag.render(src, self.path, sources)
        out: list[str] = []
        try:
            Interpreter(syms, out=out.append).run(prog)
        except PulseError as e:
            return out[self.shown:], e.diag.render(src, self.path, sources).replace(" error ", " runtime error ", 1)
        new = out[self.shown:]
        self.kept.append(code)
        self.shown = len(out)
        return new, None


def main(folder: str | None = None, inp=None, out=print) -> int:
    inp = inp or (lambda prompt: input(prompt))
    session = Session(folder or os.getcwd())
    out(f"Pulse {__version__} REPL. :help for help, :quit to leave.")
    while True:
        try:
            line = inp("pulse> ")
        except (EOFError, KeyboardInterrupt):
            out("")
            return 0
        if not line.strip():
            continue
        cmd = line.strip()
        if cmd in (":quit", ":q", ":exit"):
            return 0
        if cmd == ":help":
            out(HELP)
            continue
        if cmd == ":reset":
            session = Session(folder or os.getcwd())
            out("started again")
            continue
        if cmd == ":show":
            out("\n".join(session.kept) or "(nothing yet)")
            continue
        entry = line
        while depth(entry) > 0:
            try:
                entry += "\n" + inp("  ...> ")
            except (EOFError, KeyboardInterrupt):
                break
        lines, error = session.submit(entry)
        for ln in lines:
            out(ln)
        if error:
            out(error)


if __name__ == "__main__":
    sys.exit(main())
