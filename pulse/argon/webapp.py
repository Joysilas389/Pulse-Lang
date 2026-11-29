"""Argon in the browser: the same IDE backend, run inside the page by Pyodide (Python compiled
to WebAssembly), with no server and nothing installed.

The page's JavaScript (web/shim.js) calls `handle(method, route, query_json, body_json)` for
every API call the editor makes. What can't work inside a browser tab is switched off with a
clear message: the terminal, Git, the live preview servers, the coding agent and the AI in the
editor (they need your computer), and saved records (SQLite isn't in the browser build).
Everything else (editing, checking as you type, running, tests, the simulator, the debugger's
tools that need no process, libraries, the guide) is the real Pulse.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import secrets

from .ide import ApiProblem
from .server import ApiError, Argon, dispatch

UNAVAILABLE = {
    "term/start": "the terminal",
    "git/": "Git",
    "preview/": "the live preview",
    "agent/": "the coding agent",
    "ai/": "the AI in the editor",
    "debug/": "the debugger",
}
QUIET = {"agent/list", "preview/status", "ai/usage"}
WELCOME = '''// Welcome to Argon in your browser. Press Run to run this program.
// Your files are kept in this browser. Nothing is sent anywhere.
kg weight = 16 kg;
print("Paracetamol dose: {weight * 15 mg/kg}");
'''


class InlineRun:
    """A finished run, shaped like server.Terminal so the Run window can read it."""

    def __init__(self, output: str, code: int):
        self.argv = ["pulse"]
        self.buf = output.encode("utf-8")
        self.dropped = 0
        self.closed = True
        self.code = code

    def read(self, since: int):
        return self.buf[max(0, since):], len(self.buf)

    def write(self, data: str):
        pass

    def interrupt(self):
        pass

    def resize(self, cols: int, rows: int):
        pass

    def close(self):
        pass


class WebArgon(Argon):
    def _make_bin(self) -> str:
        return ""                                    # no terminal, so no `pulse` command needed

    def run_start(self, rel: str, what: str) -> dict:
        if what not in ("run", "test", "check"):
            raise ApiError(400, "unknown run kind")
        p = self.path(rel)
        from .. import __main__ as cli
        out = io.StringIO()
        old = os.getcwd()
        code = 0
        try:
            os.chdir(os.path.dirname(p))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                import sys
                saved_in = sys.stdin
                sys.stdin = io.StringIO("")          # a program that asks in the terminal gets no answer
                try:
                    name = os.path.basename(p)        # messages say "test.pulse:3", not the browser's inner path
                    code = cli.main([what, "--engine", "python", name] if what == "test" else [what, name]) or 0
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
                except Exception as e:  # noqa: BLE001  (shown in the Run window, like a crash in the terminal)
                    print(f"pulse: {type(e).__name__}: {e}")
                    code = 1
                finally:
                    sys.stdin = saved_in
        finally:
            os.chdir(old)
        text = out.getvalue()
        if "input" in text and "EOF" in text:
            text += "\n(This program asks for typed answers; try it in the Simulator on the right.)\n"
        tid = secrets.token_hex(6)
        self.terminals = {k: t for k, t in self.terminals.items() if not t.closed}
        self.terminals[tid] = InlineRun(text.replace("\n", "\r\n"), code)
        return {"id": tid, "command": f"pulse {what} {self.rel(p)}"}

    def simulate(self, rel: str, content: str) -> dict:
        """The simulator in-process: the browser has no separate processes. Pulse's own loop
        limit stops a program that never ends."""
        from .simulate import simulate
        p = self.path(rel, must_exist=False)
        old = os.getcwd()
        try:
            os.chdir(os.path.dirname(p) or self.root)
            res = simulate(p, content)
        finally:
            os.chdir(old)
        for d in res.get("problems", []) + ([res["stopped"]] if res.get("stopped") else []):
            if d.get("file") and os.path.isabs(d["file"]):
                try:
                    d["file"] = self.rel(os.path.realpath(d["file"]))
                except ValueError:
                    pass
        return res


_app: WebArgon | None = None


def start(root: str) -> dict:
    """Open (and on first use, make) the projects folder. Called once by the page."""
    global _app
    if not os.path.isdir(root):
        os.makedirs(root)
    if not os.listdir(root):
        with open(os.path.join(root, "welcome.pulse"), "w", encoding="utf-8") as fh:
            fh.write(WELCOME)
    _app = WebArgon(root)
    return {"root": _app.root}


def handle(method: str, route: str, query_json: str = "{}", body_json: str = "{}") -> str:
    """One API call from the page. Returns JSON: {"status": HTTP-like code, "data": ...}."""
    if _app is None:
        return json.dumps({"status": 503, "data": {"error": "Argon is still starting"}})
    for prefix, what in UNAVAILABLE.items():
        if route in QUIET:
            break                            # the page asks these on its own: answer normally
        if route == prefix or (prefix.endswith("/") and route.startswith(prefix)):
            return json.dumps({"status": 400, "data": {"error": f"{what[0].upper() + what[1:]} needs Argon on your "
                                                       "computer. Install Pulse and run: pulse argon --install"}})
    try:
        q = json.loads(query_json or "{}")
        d = json.loads(body_json or "{}")
        data = dispatch(_app, method, route, q, d)
        if route == "info":
            data = dict(data, web=True)
        return json.dumps({"status": 200, "data": data})
    except ApiError as e:
        return json.dumps({"status": e.status, "data": {"error": str(e)}})
    except ApiProblem as e:
        return json.dumps({"status": 400, "data": {"error": str(e)}})
    except OSError as e:
        return json.dumps({"status": 500, "data": {"error": f"{e.strerror or e}"}})
