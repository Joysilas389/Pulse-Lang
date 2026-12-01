"""Argon in the browser: the same IDE backend, run inside the page by Pyodide (Python compiled
to WebAssembly), with no server and nothing installed.

The page's JavaScript (web/shim.js) sends every API call the editor makes to a Web Worker
(web/worker.js), which calls `handle(method, route, query_json, body_json)` here. Every button of
Argon on a computer is here too:

  * Run, tests, the checker, the simulator, libraries, the guide: the real Pulse.
  * The terminal is a Pulse console: `pulse run|test|check|fmt|doc|...`, `ls`, `cat`, `help`.
  * Ask AI, suggestions and the coding agent call the model service straight from this browser,
    with a key the user typed here (`web/keys`). The key stays in this browser and goes only to
    the service; it is kept for this tab, or on this device if the user asks.
  * Preview shows a program's api functions and calls them, inside the page.
  * Git and the step debugger need processes a browser tab can't start: their buttons stay and
    say so, and how to get them.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import secrets
import shlex

from .ide import ApiProblem
from .server import ApiError, Argon, dispatch

ON_COMPUTER = "Install Pulse and run: pulse argon --install"
GIT_MSG = ("Git needs Argon on your computer: a browser tab can't run git. Your files are kept in this browser. "
           + ON_COMPUTER)
DEBUG_MSG = ("The step debugger needs Argon on your computer: it pauses a running program, which a browser tab "
             "can't do. Here, use the Simulator on the right, or print() the values you want to see. " + ON_COMPUTER)
APP_PREVIEW_MSG = ("A web page preview needs Argon on your computer (it runs a small web server). Here, the "
                   "Simulator on the right shows the same questions and answers. Programs with api functions "
                   "can be previewed here: choose API.")
QUIET = {"git/status"}              # asked by the page on its own: no error in the status bar
# what the page may set in this browser: the keys of the model services and their addresses
KEY_NAMES = None                    # filled from pulse.llm on first use
WELCOME = '''// Welcome to Argon in your browser. Press Run to run this program.
// Your files are kept in this browser. Nothing leaves it unless you use the AI with your own key.
kg weight = 16 kg;
print("Paracetamol dose: {weight * 15 mg/kg}");
'''


@contextlib.contextmanager
def in_folder(path: str):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def run_cli(args: list, cwd: str, stdin: str = "") -> tuple:
    """(exit code, output) of `pulse ARGS`, run inside this page instead of as a process."""
    from .. import __main__ as cli
    import sys
    out = io.StringIO()
    code = 0
    with in_folder(cwd), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        saved_in, sys.stdin = sys.stdin, io.StringIO(stdin)   # a program that asks gets only this
        try:
            code = cli.main(list(args)) or 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except Exception as e:  # noqa: BLE001  (shown like a crash in the terminal)
            print(f"pulse: {type(e).__name__}: {e}")
            code = 1
        finally:
            sys.stdin = saved_in
    return code, out.getvalue()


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


class WebConsole(InlineRun):
    """The terminal in the browser: runs `pulse ...` commands inside the page, line by line."""
    PROMPT = "pulse> "
    HELP = ("This is the Pulse console of Argon in your browser. Commands:\r\n"
            "  pulse run FILE      pulse test FILE     pulse check FILE\r\n"
            "  pulse fmt FILE      pulse doc FILE      pulse lint FILE     pulse --help\r\n"
            "  ls [FOLDER]         cat FILE            clear               help\r\n"
            "You can leave out the word pulse. A full shell (bash, git, pip) needs Argon on your computer.\r\n")

    def __init__(self, app):
        self.app = app
        self.cwd = app.root
        self.line = ""
        super().__init__("Pulse console in your browser. Type help to see the commands.\r\n" + self.PROMPT, 0)
        self.argv = None
        self.closed = False

    def _say(self, text: str) -> None:
        self.buf += text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
        if len(self.buf) > 400_000:
            self.buf = self.buf[-300_000:]

    def write(self, data: str) -> None:
        for ch in data:
            if ch in "\r\n":
                cmd, self.line = self.line, ""
                self._say(cmd + "\n")
                self._run(cmd.strip())
                self._say(self.PROMPT)
            elif ch in "\x7f\b":
                self.line = self.line[:-1]
            elif ch == "\x03":
                self.line = ""
                self._say("^C\n" + self.PROMPT)
            elif ch >= " ":
                self.line += ch

    def interrupt(self) -> None:
        self.write("\x03")

    def _run(self, cmd: str) -> None:
        if not cmd:
            return
        try:
            words = shlex.split(cmd)
        except ValueError as e:
            return self._say(f"{e}\n")
        name = words[0]
        if name == "help":
            return self._say(self.HELP)
        if name == "clear":
            self.buf = b"\x1b[2J"
            return
        if name in ("ls", "dir"):
            return self._ls(words[1:])
        if name == "cat":
            return self._cat(words[1:])
        if name == "cd":
            return self._cd(words[1:])
        if name == "pwd":
            return self._say("/" + self.app.rel(self.cwd).strip(".") + "\n")
        if name == "pulse":
            words = words[1:]
        elif name in ("python", "python3", "pip", "git", "bash", "sh", "npm", "node"):
            return self._say(f"{name} needs Argon on your computer: {ON_COMPUTER}\n")
        if not words:
            return self._say(self.HELP)
        if words[0] in ("argon", "app", "serve", "repl", "debug", "registry"):
            return self._say(f"pulse {words[0]} needs Argon on your computer: {ON_COMPUTER}\n")
        code, out = run_cli(words, self.cwd)
        self._say(out + ("" if out.endswith("\n") or not out else "\n"))
        if code:
            self._say(f"(exit code {code})\n")

    def _inside(self, rel: str) -> str:
        full = os.path.realpath(os.path.join(self.cwd, rel))
        root = os.path.realpath(self.app.root)
        if full != root and not full.startswith(root + os.sep):
            raise ApiProblem("that is outside your projects folder")
        return full

    def _ls(self, args: list) -> None:
        try:
            d = self._inside(args[0] if args else ".")
            names = sorted(n + ("/" if os.path.isdir(os.path.join(d, n)) else "") for n in os.listdir(d)
                           if not n.startswith("."))
        except (ApiProblem, OSError) as e:
            return self._say(f"ls: {getattr(e, 'strerror', None) or e}\n")
        self._say("  ".join(names) + "\n" if names else "(empty)\n")

    def _cat(self, args: list) -> None:
        if not args:
            return self._say("cat FILE\n")
        try:
            with open(self._inside(args[0]), encoding="utf-8", errors="replace") as fh:
                text = fh.read(200_000)
        except (ApiProblem, OSError) as e:
            return self._say(f"cat: {getattr(e, 'strerror', None) or e}\n")
        self._say(text + ("" if text.endswith("\n") else "\n"))

    def _cd(self, args: list) -> None:
        try:
            d = self._inside(args[0] if args else ".") if args else self.app.root
        except ApiProblem as e:
            return self._say(f"cd: {e}\n")
        if not os.path.isdir(d):
            return self._say("cd: no such folder\n")
        self.cwd = d


class PreviewProblem(Exception):
    pass


class WebPreview:
    """`pulse serve` without a server: the program's api functions, called inside the page. Has
    what preview.Preview offers for mode "api", so Argon's Preview panel and the agent use it."""

    def __init__(self, root: str, rel: str, mode: str = "api"):
        from .. import __main__ as cli
        from ..errors import PulseError
        from ..service import make_interpreter
        if mode != "api":
            raise PreviewProblem(APP_PREVIEW_MSG)
        full = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(full) or not rel.endswith(".pulse"):
            raise PreviewProblem(f"{rel} is not a .pulse file of the project")
        self.rel, self.mode, self.port, self.url = rel, mode, None, ""
        self.folder = os.path.dirname(full)
        self.log: list = []
        err = io.StringIO()
        with in_folder(self.folder), contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            compiled = cli._compile(full)
        if compiled is None:
            raise PreviewProblem(err.getvalue().strip() or "the program has errors")
        prog, syms, src, sources = compiled
        if not any(fn.decl.api for fn in syms.functions.values()):
            raise PreviewProblem(f"{rel} has no api functions. Mark one, e.g.  api function check(kg weight): mg {{ ... }}")
        self.staff = None
        staff = os.path.join(self.folder, "staff.csv")
        if os.path.isfile(staff):
            with contextlib.redirect_stderr(err):
                self.staff = cli._staff(staff)
        try:
            with in_folder(self.folder):
                self.interp = make_interpreter(prog, syms, None, out=self.log.append)
        except PulseError as e:
            raise PreviewProblem(e.diag.render(src, full, sources))

    def output(self) -> str:
        return "\n".join(self.log)[-20000:]

    def alive(self) -> bool:
        return True

    def stop(self) -> None:
        pass

    def api_list(self) -> list:
        return self.interp.api_functions()

    def call(self, function: str, args: dict, user: str = "", pin: str = "") -> tuple:
        from ..service import handle as call_api
        with in_folder(self.folder):
            code, body = call_api(self.interp, self.staff, function, json.dumps(args or {}).encode("utf-8"),
                                  user or None, pin or None)
        return code, json.dumps(body, ensure_ascii=False)


class WebArgon(Argon):
    def _make_bin(self) -> str:
        return ""                                    # no terminal, so no `pulse` command needed

    def run_start(self, rel: str, what: str) -> dict:
        if what not in ("run", "test", "check"):
            raise ApiError(400, "unknown run kind")
        p = self.path(rel)
        name = os.path.basename(p)            # messages say "test.pulse:3", not the browser's inner path
        code, text = run_cli([what, "--engine", "python", name] if what == "test" else [what, name], os.path.dirname(p))
        if "input" in text and "EOF" in text:
            text += "\n(This program asks for typed answers; try it in the Simulator on the right.)\n"
        return {"id": self._add_term(InlineRun(text.replace("\n", "\r\n"), code)), "command": f"pulse {what} {self.rel(p)}"}

    def _add_term(self, t) -> str:
        tid = secrets.token_hex(6)
        self.terminals = {k: x for k, x in self.terminals.items() if not x.closed}
        self.terminals[tid] = t
        return tid

    # ---- the terminal: a Pulse console -----------------------------------------------------------
    def term_start(self) -> dict:
        return {"id": self._add_term(WebConsole(self))}

    # ---- what a browser tab can't do: the buttons stay, and say why -------------------------------
    def git_status(self):
        raise ApiProblem(GIT_MSG)

    git_log = git_diff = git_stage = git_unstage = git_commit = git_push = git_pull = git_init = \
        lambda self, *a, **k: WebArgon.git_status(self)

    def debug_start(self, rel: str, breakpoints: list) -> dict:
        raise ApiProblem(DEBUG_MSG)

    # ---- Preview: the api functions, inside the page --------------------------------------------
    def preview_start(self, path: str, mode: str) -> dict:
        if mode != "api":
            raise ApiProblem(APP_PREVIEW_MSG)
        full = self.path(path)
        self.preview_stop()
        try:
            self._preview = WebPreview(self.root, self.rel(full), mode)
        except PreviewProblem as e:
            raise ApiProblem(f"the preview did not start: {e}")
        return self.preview_status()

    def preview_status(self) -> dict:
        pv = self.__dict__.get("_preview")
        if pv is None:
            return {"running": False}
        return {"running": True, "inline": True, "url": "", "mode": pv.mode, "path": pv.rel, "port": None,
                "output": pv.output()[-4000:]}

    # ---- keys for the model services, typed into this browser ------------------------------------
    def keys(self, d: dict) -> dict:
        names = key_names()
        if "env" in d:
            env = str(d.get("env", ""))
            if env not in names:
                raise ApiProblem("that is not a setting Argon knows")
            value = str(d.get("value") or "").strip()
            if value:
                if len(value) > 4000 or any(c in value for c in "\r\n\x00"):
                    raise ApiProblem("that does not look like a key")
                os.environ[env] = value
            else:
                os.environ.pop(env, None)
        return {"set": sorted(n for n in names if os.environ.get(n))}     # names only, never the values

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


def key_names() -> set:
    global KEY_NAMES
    if KEY_NAMES is None:
        from ..llm import PROVIDERS
        KEY_NAMES = {p["key"] for p in PROVIDERS.values() if p.get("key")}
        KEY_NAMES |= {p["base_env"] for p in PROVIDERS.values() if p.get("base_env")}
        KEY_NAMES |= {"ANTHROPIC_API_KEY", "PULSE_AGENT_PRICE"}
    return KEY_NAMES


def handle(method: str, route: str, query_json: str = "{}", body_json: str = "{}") -> str:
    """One API call from the page. Returns JSON: {"status": HTTP-like code, "data": ...}."""
    if _app is None:
        return json.dumps({"status": 503, "data": {"error": "Argon is still starting"}})
    try:
        q = json.loads(query_json or "{}")
        d = json.loads(body_json or "{}")
        if route == "web/keys":
            data = _app.keys(d if method == "POST" else {})
        elif route == "term/read" and isinstance(_app.terminals.get(d.get("id", "")), WebConsole):
            t = _app.terminals[d["id"]]          # answer at once: the page asks again soon
            raw, total = t.read(int(d.get("since", 0)))
            data = {"data": raw.decode("utf-8", "replace"), "next": total, "closed": t.closed, "code": t.code}
        else:
            data = dispatch(_app, method, route, q, d)
        if route == "info":
            data = dict(data, web=True)
        return json.dumps({"status": 200, "data": data})
    except ApiError as e:
        return json.dumps({"status": e.status, "data": {"error": str(e)}})
    except ApiProblem as e:
        return json.dumps({"status": 400, "data": {"error": str(e), "quiet": route in QUIET}})
    except OSError as e:
        return json.dumps({"status": 500, "data": {"error": f"{e.strerror or e}"}})
