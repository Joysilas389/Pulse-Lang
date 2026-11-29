"""The Pulse debug adapter: `pulse dap`.

Speaks the Debug Adapter Protocol over standard input and output, so VS Code (and other editors
with DAP support) can debug Pulse programs: breakpoints, step over / into / out, pause, the call
stack, variables (confidential values hidden) and evaluating expressions in the Debug Console.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading

from .debugger import Debugger, DebugStop, prepare


class Adapter:
    def __init__(self, inp=None, out=None):
        self.inp = inp or sys.stdin.buffer
        self.out = out or sys.stdout.buffer
        self.seq = 0
        self.lock = threading.Lock()
        self.commands: queue.Queue = queue.Queue()
        self.pending_breaks: dict = {}       # file -> [lines]
        self.dbg = None
        self.interp = None
        self.prog = None
        self.state = None                    # last "stopped" state
        self.env = None
        self.refs: dict = {}                 # variablesReference -> list of variables
        self.started = False
        self.stop_on_entry = False
        self.path = None

    # ---- transport ----------------------------------------------------------
    def read(self):
        headers = {}
        while True:
            line = self.inp.readline()
            if not line:
                return None
            line = line.decode("ascii", errors="replace").strip()
            if not line:
                break
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        return json.loads(self.inp.read(int(headers.get("content-length", 0))).decode("utf-8"))

    def send(self, msg: dict) -> None:
        with self.lock:
            self.seq += 1
            msg["seq"] = self.seq
            data = json.dumps(msg, ensure_ascii=False, default=str).encode("utf-8")
            self.out.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
            self.out.flush()

    def respond(self, req, body=None, success=True, message=None) -> None:
        msg = {"type": "response", "request_seq": req["seq"], "success": success, "command": req["command"]}
        if body is not None:
            msg["body"] = body
        if message:
            msg["message"] = message
        self.send(msg)

    def event(self, name: str, body=None) -> None:
        msg = {"type": "event", "event": name}
        if body is not None:
            msg["body"] = body
        self.send(msg)

    def output(self, text: str, category: str = "stdout") -> None:
        self.event("output", {"category": category, "output": text + "\n"})

    # ---- main loop ----------------------------------------------------------
    def serve(self) -> int:
        while True:
            req = self.read()
            if req is None:
                self.commands.put({"cmd": "stop"})
                return 0
            if req.get("type") != "request":
                continue
            try:
                done = self.handle(req)
            except Exception as e:  # noqa: BLE001
                self.respond(req, success=False, message=f"{type(e).__name__}: {e}")
                done = False
            if done:
                return 0

    def handle(self, req) -> bool:
        cmd, args = req["command"], req.get("arguments") or {}
        if cmd == "initialize":
            self.respond(req, {"supportsConfigurationDoneRequest": True, "supportsEvaluateForHovers": True,
                               "supportsTerminateRequest": True, "supportsSingleThreadExecutionRequests": False})
            self.event("initialized")
        elif cmd == "launch":
            return self.launch(req, args)
        elif cmd == "setBreakpoints":
            path = (args.get("source") or {}).get("path")
            lines = [b["line"] for b in args.get("breakpoints", [])]
            got = lines
            if self.dbg is not None:
                got = self.dbg.set_breakpoints(lines, path)
            else:
                self.pending_breaks[path] = lines
            verified = [{"verified": True, "line": g} if g is not None else
                        {"verified": False, "line": ln, "message": "no statement at or after this line"}
                        for ln, g in zip(lines, got)]
            self.respond(req, {"breakpoints": verified})
        elif cmd == "setExceptionBreakpoints":
            self.respond(req, {"breakpoints": []})
        elif cmd == "configurationDone":
            self.respond(req)
            self.start()
        elif cmd == "threads":
            self.respond(req, {"threads": [{"id": 1, "name": "Pulse program"}]})
        elif cmd == "stackTrace":
            frames = []
            if self.state:
                for i, fr in enumerate(self.state["frames"]):
                    frames.append({"id": i + 1, "name": fr["name"], "line": fr["line"], "column": 1,
                                   "source": {"name": os.path.basename(fr["file"]), "path": fr["file"]}})
            self.respond(req, {"stackFrames": frames, "totalFrames": len(frames)})
        elif cmd == "scopes":
            scopes = []
            if self.state and args.get("frameId", 1) == 1:
                for sc in self.state["scopes"]:
                    ref = len(self.refs) + 1
                    self.refs[ref] = sc["variables"]
                    scopes.append({"name": sc["scope"], "variablesReference": ref, "expensive": False})
            self.respond(req, {"scopes": scopes})
        elif cmd == "variables":
            vs = self.refs.get(args.get("variablesReference"), [])
            self.respond(req, {"variables": [{"name": v["name"], "value": v["value"], "variablesReference": 0}
                                             for v in vs]})
        elif cmd == "evaluate":
            if self.dbg is None or self.env is None:
                self.respond(req, success=False, message="the program is not stopped")
            else:
                self.respond(req, {"result": self.dbg.evaluate(args.get("expression", ""), self.env),
                                   "variablesReference": 0})
        elif cmd in ("continue", "next", "stepIn", "stepOut"):
            self.respond(req, {"allThreadsContinued": True} if cmd == "continue" else None)
            self.resume({"continue": "continue", "next": "next", "stepIn": "step", "stepOut": "out"}[cmd])
        elif cmd == "pause":
            if self.dbg is not None:
                self.dbg.mode = "pause"
            self.respond(req)
        elif cmd in ("disconnect", "terminate"):
            self.commands.put({"cmd": "stop"})
            self.respond(req)
            if cmd == "disconnect":
                return True
        else:
            self.respond(req, success=False, message=f"not supported: {cmd}")
        return False

    def launch(self, req, args) -> bool:
        path = args.get("program")
        if not path or not os.path.isfile(path):
            self.respond(req, success=False, message=f"no Pulse file to debug: {path!r}")
            return False
        self.path = path
        self.stop_on_entry = bool(args.get("stopOnEntry"))
        mock = args.get("mock") or None

        def ask(kind, spec):
            from .errors import PulseError
            raise PulseError("DataError", f"{kind}() asks a person, and the VS Code debugger can't answer it",
                             hint="debug it in Argon or with `pulse debug` in a terminal, which can ask you")
        prog, syms, interp, src, diags = prepare(path, mock, lambda t: self.output(t), ask)
        if prog is None:
            for d in diags:
                self.output(d.render(src, path), "stderr")
            self.respond(req, success=False, message="the program has errors: see the Debug Console")
            self.event("terminated")
            return False
        self.prog, self.interp = prog, interp
        self.dbg = Debugger(interp, syms, path, self.wait)
        self.dbg.prog_items = prog.items
        for file, lines in self.pending_breaks.items():
            self.dbg.set_breakpoints(lines, file)
        if self.stop_on_entry:
            self.dbg.mode = "step"
        self.respond(req)
        return False

    def start(self) -> None:
        if self.started or self.interp is None:
            return
        self.started = True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        from .errors import PulseError
        code = 0
        try:
            self.interp.run(self.prog)
        except DebugStop:
            code = 0
        except PulseError as e:
            self.output(f"{os.path.basename(self.path)}:{e.diag.line}:{e.diag.col}: [{e.diag.kind}] "
                        f"{e.diag.message}", "stderr")
            code = 2
        self.event("exited", {"exitCode": code})
        self.event("terminated")

    def wait(self, st) -> dict:
        self.env = st.pop("env")
        self.state = st
        self.refs = {}
        reason = {"breakpoint": "breakpoint", "pause": "pause"}.get(st["reason"], "step")
        if not getattr(self, "_entered", False) and self.stop_on_entry:
            reason = "entry"
        self._entered = True
        self.event("stopped", {"reason": reason, "threadId": 1, "allThreadsStopped": True})
        cmd = self.commands.get()
        self.state = None
        return cmd

    def resume(self, how: str) -> None:
        self.commands.put({"cmd": how})


def main() -> int:
    return Adapter().serve()


if __name__ == "__main__":
    sys.exit(main())
