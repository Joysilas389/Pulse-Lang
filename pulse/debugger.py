"""The Pulse debugger: breakpoints, stepping, the call stack and variables.

    pulse debug ward.pulse              stop at the first line, then type commands
    pulse debug ward.pulse -b 12 -b 30  run until line 12 or 30
    pulse debug ward.pulse --json       JSON lines on stdin/stdout (Argon uses this)

The program is verified first, exactly as with `pulse run`; a program with errors is not run.
It then runs on the Python engine (same results as the Rust engine) with a hook before every
statement. Variables that hold confidential data are shown as <confidential>, and records show
their confidential fields redacted, so a debugging session never reveals patient identities.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading

from . import ast as A


class DebugStop(BaseException):
    """The person stopped the debugging session (not an error in the program)."""


def _norm(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path))) if path else None


class Debugger:
    """Decides where to stop. `wait(event)` is called when stopped and returns the next command."""

    def __init__(self, interp, syms, path: str, wait):
        self.interp, self.syms = interp, syms
        self.path = _norm(path)
        self.wait = wait
        self.breakpoints: set = set()          # (file, line)
        self.mode = "continue"                 # continue | step | next | out | pause
        self.target = 0
        self.last = None                       # (depth, file, line) of the last stop
        self.line_of: dict = {}                # frame depth -> current line
        self.secret_names = {n for (n, _, _) in syms.tainted}
        self.confidential_fields = {f for c in syms.classes.values() for f, fi in c.fields.items() if fi.confidential}
        interp.debug_hook = self.hook

    def set_breakpoints(self, lines, file: str | None = None) -> list:
        """Set this file's breakpoints; returns the line each one really stops at (None: no statement)."""
        file = _norm(file) if file else self.path
        self.breakpoints = {b for b in self.breakpoints if b[0] != file}
        out = []
        valid = sorted(self.statement_lines(file))
        for ln in lines:
            ln = int(ln)
            # a breakpoint on a blank or comment line moves to the next statement
            target = next((v for v in valid if v >= ln), None)
            if target is not None:
                self.breakpoints.add((file, target))
            out.append(target)
        return out

    STATEMENTS = (A.Let, A.Assign, A.If, A.For, A.While, A.Return, A.Require, A.ExprStmt, A.ForC, A.Try,
                  A.Throw, A.Switch, A.Break, A.Continue, A.Emit, A.Assert, A.AssertThrows, A.Object)

    def statement_lines(self, file: str) -> set:
        """Lines where a statement starts (a breakpoint elsewhere moves to the next of these)."""
        out = set()
        seen = set()

        def walk(n):
            if id(n) in seen:
                return
            seen.add(id(n))
            if isinstance(n, (list, tuple)):
                for x in n:
                    walk(x)
                return
            if not isinstance(n, A.Node):
                return
            if isinstance(n, self.STATEMENTS) and _norm(getattr(n, "file", None) or self.path) == file:
                out.add(n.line)
            for v in vars(n).values():
                if isinstance(v, (A.Node, list, tuple)):
                    walk(v)
        walk(self.prog_items)
        return out

    # called by the interpreter before every statement
    def hook(self, node, env) -> None:
        if isinstance(node, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.EnumDecl, A.TypeDecl, A.ProtocolDecl)):
            return
        depth = len(self.interp.frames)
        file = _norm(getattr(node, "file", None) or self.path)
        line = node.line
        self.line_of[depth] = (file, line)
        for d in [d for d in self.line_of if d > depth]:
            del self.line_of[d]
        here = (depth, file, line)
        reason = None
        if (file, line) in self.breakpoints and here != self.last:
            reason = "breakpoint"
        elif self.mode in ("step", "pause"):
            reason = "pause" if self.mode == "pause" else "step"
        elif self.mode == "next" and depth <= self.target and here != self.last:
            reason = "step"
        elif self.mode == "out" and depth < self.target:
            reason = "step"
        if reason is None:
            if here != self.last and self.last is not None and self.last[0] == depth:
                self.last = None
            return
        self.last = here
        self.stopped(reason, file, line, env)

    def stopped(self, reason: str, file: str, line: int, env) -> None:
        while True:
            cmd = self.wait(self.state(reason, file, line, env))
            name = cmd.get("cmd")
            if name in ("continue", "c"):
                self.mode = "continue"
                return
            if name in ("step", "s"):
                self.mode = "step"
                return
            if name in ("next", "n"):
                self.mode, self.target = "next", len(self.interp.frames)
                return
            if name in ("out", "o"):
                self.mode, self.target = "out", len(self.interp.frames)
                return
            if name in ("stop", "q", "quit"):
                raise DebugStop()
            # anything else (breakpoints, evaluate) was answered by wait(); stay stopped

    # ---- what the person sees --------------------------------------------------
    def show(self, name: str, value) -> str:
        from .interpreter import fmt, Instance, PSet, PQueue
        records = isinstance(value, Instance) or (
            isinstance(value, (list, PSet, PQueue)) and value and all(isinstance(x, Instance) for x in value))
        if name in self.secret_names and not records:
            return "<confidential>"
        text = fmt(value)
        return text if len(text) <= 500 else text[:497] + "..."

    def variables(self, env) -> list:
        scopes = []
        seen = set()
        local = []
        e = env
        top = self.interp.frames[0][1]
        while e is not None and e is not top:
            for k, v in e.vars.items():
                if k.startswith(" ") or k in seen:
                    continue
                seen.add(k)
                local.append({"name": "this" if k == "self" else k, "value": self.show(k, v)})
            e = e.parent
        if local:
            scopes.append({"scope": "Local", "variables": local})
        if top is not None:
            glob = [{"name": k, "value": self.show(k, v)} for k, v in top.vars.items()
                    if not k.startswith(" ") and k not in seen]
            scopes.append({"scope": "Program", "variables": glob})
        return scopes

    def state(self, reason, file, line, env) -> dict:
        frames = []
        for depth in range(len(self.interp.frames), 0, -1):
            name = self.interp.frames[depth - 1][0]
            f, ln = self.line_of.get(depth, (file, line))
            frames.append({"name": name, "file": f, "line": ln})
        return {"event": "stopped", "reason": reason, "file": file, "line": line, "frames": frames,
                "scopes": self.variables(env), "env": env}

    def evaluate(self, text: str, env) -> str:
        """The value of an expression at the current line (read-only use is up to the person)."""
        from .lexer import tokenize
        from .parser import Parser
        try:
            p = Parser(tokenize(text))
            node = p.expression()
        except Exception as e:  # noqa: BLE001
            return f"can't read that: {e}"
        names = []

        def walk(n):
            if isinstance(n, A.Name):
                names.append(n.name)
            if isinstance(n, A.Member) and n.name in self.confidential_fields:
                names.append(" confidential")
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
        walk(node)
        if " confidential" in names:
            return "<confidential>"
        try:
            value = self.interp.eval(node, env)
        except KeyError as e:
            return f"'{e.args[0]}' has no value here"
        except Exception as e:  # noqa: BLE001 - show the error instead of ending the session
            msg = getattr(getattr(e, "diag", None), "message", None) or str(e)
            return f"error: {msg}"
        if any(n in self.secret_names for n in names):
            return self.show(names[0], value) if len(names) == 1 else "<confidential>"
        return self.show("", value)


def prepare(path: str, mock: str | None, out, ask):
    from . import compile_source
    from .errors import CompileErrors, PulseError
    from .interpreter import Interpreter
    with open(path, encoding="utf-8-sig") as fh:
        src = fh.read()
    try:
        prog, syms, warnings = compile_source(src, path)
    except (CompileErrors, PulseError) as e:
        diags = e.diags if isinstance(e, CompileErrors) else [e.diag]
        return None, None, None, src, diags
    model = None
    if mock:
        from .model import ScriptedProvider
        model = ScriptedProvider(mock)
    interp = Interpreter(syms, out=out, model=model, ask=ask)
    return prog, syms, interp, src, warnings


# ---- the terminal debugger -----------------------------------------------------------
HELP = """commands:
  c  continue          n  next line (step over)   s  step into   o  step out
  b LINE  breakpoint   d LINE  delete breakpoint  l  list code around this line
  v  variables         p EXPR  print a value      w  where (call stack)
  q  quit              h  this help"""


def cli(path: str, breaks: list, mock: str | None, as_json: bool) -> int:
    if as_json:
        return json_session(path, breaks, mock)
    from .errors import PulseError
    prog, syms, interp, src, diags = prepare(path, mock, print, None)
    if prog is None:
        for d in diags:
            print(d.render(src, path), file=sys.stderr)
        print("verification failed: nothing was run", file=sys.stderr)
        return 1
    lines = src.split("\n")

    def wait(st):
        env = st["env"]
        rel = os.path.basename(st["file"])
        code = lines[st["line"] - 1] if _norm(st["file"]) == dbg.path and st["line"] <= len(lines) else ""
        print(f"-> {rel}:{st['line']}  ({st['reason']})")
        print(f"  {st['line']:>4} | {code.strip()}")
        while True:
            try:
                raw = input("(pulse) ").strip()
            except EOFError:
                return {"cmd": "stop"}
            if not raw:
                raw = "n"
            cmd, _, arg = raw.partition(" ")
            if cmd in ("c", "n", "s", "o", "q", "continue", "next", "step", "out", "quit"):
                return {"cmd": cmd}
            if cmd == "h":
                print(HELP)
            elif cmd == "b":
                if arg.strip().isdigit():
                    cur = {ln for f, ln in dbg.breakpoints if f == dbg.path}
                    dbg.set_breakpoints(sorted(cur | {int(arg)}))
                    print("breakpoints: " + ", ".join(str(ln) for _, ln in sorted(dbg.breakpoints)))
                else:
                    print("breakpoints: " + (", ".join(str(ln) for _, ln in sorted(dbg.breakpoints)) or "none"))
            elif cmd == "d" and arg.strip().isdigit():
                cur = {ln for f, ln in dbg.breakpoints if f == dbg.path} - {int(arg)}
                dbg.set_breakpoints(sorted(cur))
                print("breakpoints: " + (", ".join(str(ln) for _, ln in sorted(dbg.breakpoints)) or "none"))
            elif cmd == "l":
                for i in range(max(1, st["line"] - 4), min(len(lines), st["line"] + 4) + 1):
                    mark = "->" if i == st["line"] else ("B " if (dbg.path, i) in dbg.breakpoints else "  ")
                    print(f"{mark}{i:>4} | {lines[i - 1]}")
            elif cmd == "v":
                for sc in st["scopes"]:
                    print(f"{sc['scope']}:")
                    for v in sc["variables"]:
                        print(f"  {v['name']} = {v['value']}")
            elif cmd == "p" and arg:
                print(dbg.evaluate(arg, env))
            elif cmd == "w":
                for fr in st["frames"]:
                    print(f"  {fr['name']}  ({os.path.basename(fr['file'])}:{fr['line']})")
            else:
                print("unknown command; type h for help")

    dbg = Debugger(interp, syms, path, wait)
    dbg.prog_items = prog.items
    if breaks:
        dbg.set_breakpoints([int(b) for b in breaks])
        got = sorted({ln for _, ln in dbg.breakpoints})
        print(f"Pulse debugger: running to line {', '.join(map(str, got)) or '(none)'}. Type h at a stop for help.")
    else:
        dbg.mode = "step"
        print("Pulse debugger: stopped at the first line. Type h for help.")
    try:
        interp.run(prog)
    except DebugStop:
        print("debugging stopped")
        return 0
    except PulseError as e:
        print(e.diag.render(src, path), file=sys.stderr)
        return 2
    print("the program finished")
    return 0


# ---- JSON lines (Argon) -----------------------------------------------------------
def json_session(path: str, breaks: list, mock: str | None) -> int:
    from .errors import PulseError
    lock = threading.Lock()
    real_out = sys.stdout
    sys.stdout = sys.stderr            # the program's own print() calls must not break the protocol

    def emit(ev: dict) -> None:
        with lock:
            real_out.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
            real_out.flush()

    commands: queue.Queue = queue.Queue()
    state = {"dbg": None, "env": None}

    def reader():
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            dbg = state["dbg"]
            if cmd.get("cmd") == "breakpoints" and dbg is not None:
                got = dbg.set_breakpoints(cmd.get("lines", []), cmd.get("file"))
                emit({"event": "breakpoints", "lines": sorted({g for g in got if g is not None})})
            elif cmd.get("cmd") == "pause" and dbg is not None:
                dbg.mode = "pause"
            else:
                commands.put(cmd)
        commands.put({"cmd": "stop"})

    def ask(kind, spec):
        emit({"event": "ask", "kind": kind, "spec": spec})
        while True:
            cmd = commands.get()
            if cmd.get("cmd") == "answer":
                return cmd.get("value")
            if cmd.get("cmd") == "stop":
                raise DebugStop()

    ask.retry = True
    prog, syms, interp, src, diags = prepare(path, mock, lambda text: emit({"event": "output", "text": text}), ask)
    if prog is None:
        emit({"event": "error", "verify": True,
              "problems": [{"kind": d.kind, "message": d.message, "line": d.line, "col": d.col, "hint": d.hint}
                           for d in diags]})
        emit({"event": "exited", "code": 1})
        return 1

    def wait(st):
        env = st.pop("env")
        state["env"] = env
        emit(st)
        while True:
            cmd = commands.get()
            if cmd.get("cmd") == "evaluate":
                emit({"event": "value", "expr": cmd.get("expr", ""), "value": dbg.evaluate(cmd.get("expr", ""), env)})
                continue
            if cmd.get("cmd") == "answer":
                continue
            return cmd

    dbg = Debugger(interp, syms, path, wait)
    dbg.prog_items = prog.items
    state["dbg"] = dbg
    if breaks:
        dbg.set_breakpoints([int(b) for b in breaks])
    threading.Thread(target=reader, daemon=True).start()
    emit({"event": "started", "breakpoints": sorted(ln for _, ln in dbg.breakpoints)})
    code = 0
    try:
        interp.run(prog)
    except DebugStop:
        code = 0
    except PulseError as e:
        d = e.diag
        emit({"event": "error", "kind": d.kind, "message": d.message, "line": d.line, "col": d.col, "hint": d.hint})
        code = 2
    emit({"event": "exited", "code": code})
    return code
