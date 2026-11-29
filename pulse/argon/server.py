"""Argon server: serves the IDE page and a small JSON API on this device only.

Security:
  * listens on 127.0.0.1 only, so other devices on the Wi-Fi cannot reach it;
  * every API call needs the secret token printed at start-up (other web pages you
    visit cannot guess it, so they cannot use the terminal or files);
  * the Host header must be localhost/127.0.0.1 (stops DNS-rebinding tricks);
  * a request a web page makes must come from Argon's own page (the Origin header), so
    other websites can't call the API even if they learnt the token;
  * files can only be read or written inside the project folder.
"""
from __future__ import annotations

import json
import mimetypes
import re
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .. import __version__, compile_source
from ..errors import CompileErrors, PulseError
from .agent import AgentMixin
from .assist import AssistMixin
from .ide import ApiProblem, DebugMixin, GitMixin, NavMixin

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
PULSE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".mypy_cache", ".pytest_cache"}
MAX_FILE = 2_000_000
MAX_TREE = 3000
SIM_TIMEOUT = 8


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---- terminal ------------------------------------------------------------------------
class Terminal:
    """A shell in the project folder. Uses a pseudo-terminal where available (Linux, Termux,
    macOS) so programs that ask questions (form, confirm) work; plain pipes otherwise."""

    def __init__(self, cwd: str, env: dict, argv: list | None = None):
        self.argv = argv
        self.code = None                 # exit code once finished
        self.buf = bytearray()
        self.dropped = 0                 # bytes trimmed from the front of buf
        self.lock = threading.Lock()
        self.closed = False
        if argv is None:
            argv = clean_shell()
        try:
            import pty
            master, slave = pty.openpty()
            self.proc = subprocess.Popen(argv, cwd=cwd, env=env,
                                         stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            os.close(slave)
            self.fd = master
            self.pipe = None
        except (ImportError, OSError):
            self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.fd = None
            self.pipe = self.proc.stdout
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                data = os.read(self.fd, 4096) if self.fd is not None else self.pipe.read1(4096)
            except OSError:
                data = b""
            if not data:
                try:
                    self.code = self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.code = None
                self.closed = True
                return
            with self.lock:
                self.buf += data
                if len(self.buf) > 400_000:            # keep the last part only
                    cut = len(self.buf) - 300_000
                    del self.buf[:cut]
                    self.dropped += cut

    def read(self, since: int):
        with self.lock:
            total = self.dropped + len(self.buf)
            start = max(0, since - self.dropped)
            return bytes(self.buf[start:]), total

    def write(self, data: str):
        raw = data.encode("utf-8")
        if self.fd is not None:
            os.write(self.fd, raw)
        else:
            self.proc.stdin.write(raw.replace(b"\x03", b""))
            self.proc.stdin.flush()

    def interrupt(self):
        if self.argv is not None:                  # a Run: stop the whole program
            try:
                os.killpg(self.proc.pid, 2) if os.name != "nt" else self.proc.terminate()
            except OSError:
                pass
            return
        if self.fd is not None:
            os.write(self.fd, b"\x03")
        else:
            try:
                self.proc.send_signal(2)
            except OSError:
                pass

    def resize(self, cols: int, rows: int):
        if self.fd is None:
            return
        try:
            import fcntl
            import struct
            import termios
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except (ImportError, OSError):
            pass

    def close(self):
        try:
            if os.name != "nt":
                os.killpg(self.proc.pid, 9)       # also stops anything it started
            else:
                self.proc.kill()
        except OSError:
            pass


def clean_shell() -> list:
    """A shell that does NOT read your personal startup files (~/.bashrc, ~/.profile...),
    so things they start (servers, banners) don't appear in Argon's terminal."""
    if os.name == "nt":
        return [os.environ.get("COMSPEC", "cmd.exe")]
    for sh in ("bash",):
        path = shutil.which(sh)
        if path:
            return [path, "--norc", "--noprofile", "-i"]
    return [shutil.which("sh") or "/bin/sh", "-i"]


# ---- the IDE backend -----------------------------------------------------------------
class Argon(NavMixin, DebugMixin, GitMixin, AgentMixin, AssistMixin):
    def __init__(self, root: str):
        self.root = os.path.realpath(root)
        self.token = secrets.token_urlsafe(24)
        self.last_seen = time.time()         # the last API call (the page pings every minute)
        self.stopping = threading.Event()
        self.terminals: dict = {}
        self.compiled: dict = {}      # path -> (prog, syms) of the last version that compiled
        self.bin = self._make_bin()

    def _make_bin(self) -> str:
        """A folder with a `pulse` command for the terminal, whether or not pulse is installed."""
        import tempfile
        d = tempfile.mkdtemp(prefix="argon-bin-")
        if os.name == "nt":
            with open(os.path.join(d, "pulse.bat"), "w") as fh:
                fh.write(f'@set PYTHONPATH={PULSE_ROOT};%PYTHONPATH%\n@"{sys.executable}" -m pulse %*\n')
        else:
            p = os.path.join(d, "pulse")
            with open(p, "w") as fh:
                fh.write(f'#!/bin/sh\nPYTHONPATH="{PULSE_ROOT}${{PYTHONPATH:+:$PYTHONPATH}}" exec "{sys.executable}" -m pulse "$@"\n')
            os.chmod(p, 0o755)
        return d

    def env(self) -> dict:
        env = dict(os.environ)
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = PULSE_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["TERM"] = "dumb"
        env["PS1"] = "\\W $ "
        env.pop("PROMPT_COMMAND", None)
        env.pop("ENV", None)                     # sh/dash read $ENV at start: skip it too
        env.pop("BASH_ENV", None)
        env["PYTHONUNBUFFERED"] = "1"
        return env

    # paths
    def path(self, rel: str, must_exist: bool = True) -> str:
        if not isinstance(rel, str) or "\x00" in rel:
            raise ApiError(400, "bad path")
        full = os.path.realpath(os.path.join(self.root, rel.lstrip("/\\")))
        if full != self.root and not full.startswith(self.root + os.sep):
            raise ApiError(403, "that path is outside the project folder")
        if must_exist and not os.path.exists(full):
            raise ApiError(404, f"{rel} does not exist")
        return full

    def rel(self, full: str) -> str:
        return os.path.relpath(full, self.root).replace(os.sep, "/")

    # files
    def tree(self) -> dict:
        count = [0]

        def walk(d):
            items = []
            try:
                names = sorted(os.listdir(d), key=lambda n: (not os.path.isdir(os.path.join(d, n)), n.lower()))
            except OSError:
                return items
            for n in names:
                if count[0] >= MAX_TREE:
                    break
                p = os.path.join(d, n)
                if n in SKIP_DIRS or (n.startswith(".") and n not in (".gitignore",)):
                    continue
                count[0] += 1
                if os.path.isdir(p) and not os.path.islink(p):
                    items.append({"name": n, "path": self.rel(p), "dir": True, "children": walk(p)})
                else:
                    items.append({"name": n, "path": self.rel(p), "dir": False})
            return items

        return {"name": os.path.basename(self.root) or self.root, "root": self.root, "children": walk(self.root),
                "truncated": count[0] >= MAX_TREE}

    def read_file(self, rel: str) -> dict:
        p = self.path(rel)
        if os.path.isdir(p):
            raise ApiError(400, "that is a folder")
        if os.path.getsize(p) > MAX_FILE:
            raise ApiError(413, "file is too large to edit here")
        with open(p, "rb") as fh:
            raw = fh.read()
        if b"\x00" in raw[:4096]:
            raise ApiError(415, "this looks like a binary file (e.g. a database); it can't be edited as text")
        return {"path": self.rel(p), "content": raw.decode("utf-8", errors="replace"), "mtime": os.path.getmtime(p)}

    def write_file(self, rel: str, content: str) -> dict:
        if not isinstance(content, str) or len(content) > MAX_FILE:
            raise ApiError(413, "content too large")
        p = self.path(rel, must_exist=False)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".argon-tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        os.replace(tmp, p)
        return {"path": self.rel(p), "mtime": os.path.getmtime(p)}

    def new(self, rel: str, kind: str) -> dict:
        p = self.path(rel, must_exist=False)
        if os.path.exists(p):
            raise ApiError(409, f"{rel} already exists")
        if kind == "folder":
            os.makedirs(p)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            starter = ""
            if p.endswith(".pulse"):
                starter = "// " + os.path.basename(p) + "\n\necho \"Hello from Pulse\";\n"
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(starter)
        return {"path": self.rel(p)}

    def rename(self, src: str, dst: str) -> dict:
        a, b = self.path(src), self.path(dst, must_exist=False)
        if a == self.root:
            raise ApiError(400, "cannot rename the project folder")
        if os.path.exists(b):
            raise ApiError(409, f"{dst} already exists")
        os.makedirs(os.path.dirname(b), exist_ok=True)
        os.replace(a, b)
        return {"path": self.rel(b)}

    def delete(self, rel: str) -> dict:
        p = self.path(rel)
        if p == self.root:
            raise ApiError(400, "cannot delete the project folder")
        if os.path.isdir(p):
            shutil.rmtree(p)
        else:
            os.remove(p)
        return {"deleted": rel}

    # Pulse
    def check(self, rel: str, content: str) -> dict:
        p = self.path(rel, must_exist=False)
        try:
            prog, syms, warnings = compile_source(content, p)
        except CompileErrors as ce:
            return {"problems": [self._diag(d) for d in ce.diags], "outline": None}
        except PulseError as e:
            return {"problems": [self._diag(e.diag)], "outline": None}
        except RecursionError:
            return {"problems": [{"kind": "SyntaxError", "message": "the code is nested too deeply", "line": 1,
                                  "col": 1, "hint": None, "severity": "error", "file": rel}], "outline": None}
        self.compiled[os.path.realpath(p)] = (prog, syms)
        return {"problems": [self._diag(d) for d in warnings], "outline": self._outline(prog, syms, p)}

    def complete(self, rel: str, content: str, offset: int) -> dict:
        """What can follow the dot at `offset`: fields, actions, enum values or a library's functions."""
        from .complete import complete
        from ..packages import library_root
        p = self.path(rel, must_exist=False)
        offset = max(0, min(int(offset), len(content)))
        # Compile the code as it is now, without the half-typed `.name`, so new variables are known;
        # if that fails, use the last version that compiled.
        before = content[:offset]
        m = re.search(r"\.[A-Za-z_0-9]*$", before)
        compiled = None
        if m:
            ls, le = before.rfind("\n") + 1, content.find("\n", offset)
            le = len(content) if le < 0 else le
            # first without `.name`, then without the whole line (`echo patient` alone may be a PHI error)
            for attempt in (before[:m.start()] + content[offset:], content[:ls] + content[le:]):
                try:
                    prog, syms, _ = compile_source(attempt, p)
                    compiled = self.compiled[os.path.realpath(p)] = (prog, syms)
                    break
                except (CompileErrors, PulseError, RecursionError):
                    pass
            else:
                compiled = self.compiled.get(os.path.realpath(p))
        return complete(compiled, p, content, offset, library_root(os.path.dirname(p) or self.root))

    def hover(self, rel: str, content: str, offset: int) -> dict:
        """What the word at `offset` is: its type and units, and whether it is confidential."""
        from .complete import hover
        from ..packages import library_root
        p = self.path(rel, must_exist=False)
        try:
            prog, syms, _ = compile_source(content, p)
            compiled = self.compiled[os.path.realpath(p)] = (prog, syms)
        except (CompileErrors, PulseError, RecursionError):
            compiled = self.compiled.get(os.path.realpath(p))
        return hover(compiled, p, content, int(offset), library_root(os.path.dirname(p) or self.root))

    def _diag(self, d) -> dict:
        f = d.file
        if f:
            try:
                f = self.rel(os.path.realpath(f)) if os.path.isabs(f) else f
            except ValueError:
                pass
        return {"kind": d.kind, "message": d.message, "line": d.line, "col": d.col, "hint": d.hint,
                "severity": getattr(d, "severity", "error"), "file": f}

    def _outline(self, prog, syms, path) -> dict:
        from .. import ast as A
        here = os.path.realpath(path)

        def mine(n):
            f = getattr(n, "file", None)
            return f is None or os.path.realpath(f) == here
        out = {"classes": [], "functions": [], "agents": [], "enums": [], "protocols": [], "names": []}
        for c in syms.classes.values():
            out["names"] += [c.name] + list(c.fields) + list(c.methods)
            if mine(c.decl) and not getattr(c.decl, "builtin", False):
                out["classes"].append({"name": c.name, "line": c.decl.line,
                                       "fields": [{"name": f.name, "type": str(f.type), "confidential": f.confidential}
                                                  for f in c.fields.values()],
                                       "methods": list(c.methods)})
        for f in syms.functions.values():
            out["names"].append(f.name)
            if mine(f.decl):
                out["functions"].append({"name": f.name, "line": f.decl.line, "api": f.decl.api,
                                         "params": [p.name for p in f.decl.params]})
        for a in syms.agents.values():
            out["names"] += [a.name] + list(a.methods)
            if mine(a.decl):
                out["agents"].append({"name": a.name, "line": a.decl.line, "actions": list(a.methods)})
        for e in syms.enums.values():
            out["names"] += [e.name] + list(e.values)
        for item in prog.items:
            if isinstance(item, A.EnumDecl) and mine(item):
                out["enums"].append({"name": item.name, "line": item.line, "values": list(item.values)})
            if isinstance(item, A.ProtocolDecl) and mine(item):
                out["protocols"].append({"name": item.name, "line": item.line})
            if isinstance(item, A.Let):
                out["names"].append(item.name)
        out["names"] += list(syms.top_vars)
        out["names"] = sorted(set(out["names"]))
        return out

    def simulate(self, rel: str, content: str) -> dict:
        p = self.path(rel, must_exist=False)
        try:
            r = subprocess.run([sys.executable, "-m", "pulse.argon.simulate", p], input=content.encode("utf-8"),
                               capture_output=True, timeout=SIM_TIMEOUT, cwd=os.path.dirname(p) or self.root,
                               env=self.env())
        except subprocess.TimeoutExpired:
            return {"ok": False, "timeout": True, "output": [], "problems": [], "alerts": [], "doses": [],
                    "logs": [], "files": [], "variables": [], "audit": [], "ms": SIM_TIMEOUT * 1000,
                    "stopped": {"kind": "Timeout", "message": f"the simulation took over {SIM_TIMEOUT} seconds "
                                "and was stopped (a loop that never ends, or a long wait?)", "line": 0, "col": 0}}
        try:
            res = json.loads(r.stdout.decode("utf-8") or "{}")
        except ValueError:
            raise ApiError(500, "simulator failed: " + r.stderr.decode("utf-8", errors="replace")[-500:])
        for d in res.get("problems", []) + ([res["stopped"]] if res.get("stopped") else []):
            if d.get("file") and os.path.isabs(d["file"]):
                try:
                    d["file"] = self.rel(os.path.realpath(d["file"]))
                except ValueError:
                    pass
        return res

    def doc(self, rel: str, content: str) -> dict:
        from ..docgen import generate
        p = self.path(rel, must_exist=False)
        try:
            prog, syms, _ = compile_source(content, p)
        except CompileErrors as ce:
            return {"markdown": "Fix the errors first:\n\n" + "\n".join(f"- line {d.line}: {d.message}"
                                                                        for d in ce.diags if d.severity == "error")}
        title = os.path.splitext(os.path.basename(p))[0]
        return {"markdown": generate(prog, syms, title)}

    # libraries
    def libs(self) -> dict:
        from .. import packages as P
        root = P.library_root(self.root)
        have = P.installed(root)
        try:
            avail, err = P.available(), None
        except P.PackageError as e:
            avail, err = {}, str(e)
        names = set()
        mains = [P.library_main(root, n) for n in have]
        mains.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", "ehr.pulse"))
        for main in mains:
            if not main:
                continue
            try:
                with open(main, encoding="utf-8") as fh:
                    _, syms, _ = compile_source(fh.read(), main, lib_root=root)
            except (CompileErrors, PulseError, OSError):
                continue
            names.update(syms.functions)
            for c in syms.classes.values():
                names.add(c.name)
                names.update(c.fields)
            for e in syms.enums.values():
                names.add(e.name)
                names.update(e.values)
        return {"names": sorted(names), "installed": have, "available": {n: {"description": p.get("description", ""),
                                                     "latest": p.get("latest", "")} for n, p in avail.items()},
                "error": err, "project": P.find_project(self.root) is not None}

    def lib_action(self, action: str, name: str) -> dict:
        from .. import packages as P
        lines = []
        try:
            if not P.find_project(self.root):
                P.init_project(self.root)
                lines.append("created pulse.json for this project")
            root = P.library_root(self.root)
            if action == "install":
                P.install(root, name, out=lines.append)
            else:
                P.remove(root, name, out=lines.append)
        except P.PackageError as e:
            raise ApiError(400, str(e))
        return {"messages": lines}

    # docs
    def docs(self) -> dict:
        out = []
        gdir = os.path.join(PULSE_ROOT, "docs", "guide")
        if os.path.isdir(gdir):                 # the beginner guide, chapter by chapter
            for n in sorted(os.listdir(gdir)):
                if n.endswith(".md"):
                    with open(os.path.join(gdir, n), encoding="utf-8") as fh:
                        first = fh.readline().strip()
                    out.append({"id": "guide/" + n, "group": "Guide",
                                "title": first.lstrip("# ").strip() or n[:-3]})
        ddir = os.path.join(PULSE_ROOT, "docs")
        if os.path.isdir(ddir):
            for n in sorted(os.listdir(ddir)):
                if n.endswith(".md"):
                    out.append({"id": "docs/" + n, "group": "Reference",
                                "title": n[:-3].replace("_", " ").title()})
        from .. import packages as P
        root = P.library_root(self.root)
        for name in P.installed(root):
            if os.path.isfile(os.path.join(root, P.MODULES, name, "README.md")):
                out.append({"id": f"lib/{name}", "group": "Installed libraries", "title": f"Library: {name}"})
        return {"docs": out}

    def doc_page(self, did: str) -> dict:
        from .. import packages as P
        if did.startswith("guide/"):
            name = os.path.basename(did[6:])
            p = os.path.join(PULSE_ROOT, "docs", "guide", name)
        elif did.startswith("docs/"):
            name = os.path.basename(did[5:])
            p = os.path.join(PULSE_ROOT, "docs", name)
        elif did.startswith("lib/"):
            name = os.path.basename(did[4:])
            p = os.path.join(P.library_root(self.root), P.MODULES, name, "README.md")
        else:
            raise ApiError(404, "unknown document")
        if not p.endswith(".md") or not os.path.isfile(p):
            raise ApiError(404, "document not found")
        with open(p, encoding="utf-8") as fh:
            return {"markdown": fh.read()}

    # terminal
    def term_start(self) -> dict:
        tid = secrets.token_hex(6)
        self.terminals[tid] = Terminal(self.root, self.env())
        return {"id": tid}

    def run_start(self, rel: str, what: str) -> dict:
        """Run `pulse run|test file` directly (no shell): the Run window shows only its output."""
        if what not in ("run", "test", "check"):
            raise ApiError(400, "unknown run kind")
        p = self.path(rel)
        old = [k for k, t in self.terminals.items() if t.argv is not None and t.closed]
        for k in old:                                # forget finished runs
            self.terminals.pop(k, None)
        tid = secrets.token_hex(6)
        self.terminals[tid] = Terminal(os.path.dirname(p), self.env(), [sys.executable, "-m", "pulse", what, p])
        return {"id": tid, "command": f"pulse {what} {self.rel(p)}"}

    def term(self, tid: str) -> Terminal:
        t = self.terminals.get(tid)
        if t is None:
            raise ApiError(404, "terminal closed")
        return t


# ---- HTTP ---------------------------------------------------------------------------
def make_handler(app: Argon):
    class H(BaseHTTPRequestHandler):
        server_version = "Argon"

        def log_message(self, *a):
            pass

        def _send(self, status, body: bytes, ctype="application/json; charset=utf-8", extra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                             "connect-src 'self'; frame-src http://127.0.0.1:* http://localhost:*; frame-ancestors 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, data):
            self._send(status, json.dumps(data).encode("utf-8"))

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost", "::1")

        def _origin_ok(self) -> bool:
            # browsers name the page that made a request; only Argon's own page may call the API
            origin = self.headers.get("Origin")
            if origin is None:
                return True                # not from a web page (curl, tests, the agent CLI)
            u = urlsplit(origin)
            return (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1")
                    and u.netloc == (self.headers.get("Host") or ""))

        def _authorized(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-Argon-Token", ""), app.token)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_FILE * 2:
                raise ApiError(413, "request too large")
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            except ValueError:
                raise ApiError(400, "bad JSON")
            if not isinstance(data, dict):
                raise ApiError(400, "expected a JSON object")
            return data

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _handle(self, method):
            if not self._host_ok():
                return self._send(403, b"Argon only answers on this device (localhost)", "text/plain")
            url = urlsplit(self.path)
            if not url.path.startswith("/api/"):
                if method != "GET":
                    return self._send(405, b"", "text/plain")
                return self._static(url.path)
            if not self._origin_ok():
                return self._json(403, {"error": "Argon only answers its own page, not other websites"})
            if not self._authorized():
                return self._json(401, {"error": "missing or wrong Argon token: open the address Argon printed"})
            app.last_seen = time.time()
            q = {k: v[-1] for k, v in parse_qs(url.query).items()}
            try:
                data = self._body() if method == "POST" else {}
                res = self._route(method, url.path[5:], q, data)
                self._json(200, res)
            except ApiError as e:
                self._json(e.status, {"error": str(e)})
            except ApiProblem as e:
                self._json(400, {"error": str(e)})
            except OSError as e:
                self._json(500, {"error": f"{e.strerror or e}"})

        def _route(self, method, route, q, d):
            if route == "ping":
                return {"ok": True}
            if route == "info":
                return {"version": __version__, "root": app.root, "name": os.path.basename(app.root)}
            if route == "tree":
                return app.tree()
            if route == "file" and method == "GET":
                return app.read_file(q.get("path", ""))
            if route == "libs":
                return app.libs()
            if route == "docs":
                return app.docs()
            if method != "POST":
                raise ApiError(405, "use POST")
            if route == "file":
                return app.write_file(d.get("path", ""), d.get("content", ""))
            if route == "new":
                return app.new(d.get("path", ""), d.get("kind", "file"))
            if route == "rename":
                return app.rename(d.get("from", ""), d.get("to", ""))
            if route == "delete":
                return app.delete(d.get("path", ""))
            if route == "check":
                return app.check(d.get("path", "untitled.pulse"), d.get("content", ""))
            if route == "complete":
                return app.complete(d.get("path", ""), d.get("content", ""), d.get("offset", 0))
            if route == "hover":
                return app.hover(d.get("path", ""), d.get("content", ""), d.get("offset", 0))
            if route == "simulate":
                return app.simulate(d.get("path", "untitled.pulse"), d.get("content", ""))
            if route == "doc":
                return app.doc(d.get("path", "untitled.pulse"), d.get("content", ""))
            if route in ("libs/install", "libs/remove"):
                return app.lib_action(route.split("/")[1], d.get("name", ""))
            if route == "docs/page":
                return app.doc_page(d.get("id", ""))
            if route == "term/start":
                return app.term_start()
            if route == "run/start":
                return app.run_start(d.get("path", ""), d.get("what", "run"))
            if route == "term/read":
                t = app.term(d.get("id", ""))
                deadline = time.time() + 0.8              # gentle long-poll
                since = int(d.get("since", 0))
                while True:
                    data, total = t.read(since)
                    if data or t.closed or time.time() > deadline:
                        return {"data": data.decode("utf-8", errors="replace"), "next": total, "closed": t.closed,
                                "code": t.code}
                    time.sleep(0.05)
            if route == "term/write":
                app.term(d.get("id", "")).write(d.get("data", ""))
                return {"ok": True}
            if route == "term/interrupt":
                app.term(d.get("id", "")).interrupt()
                return {"ok": True}
            if route == "term/resize":
                app.term(d.get("id", "")).resize(int(d.get("cols", 80)), int(d.get("rows", 24)))
                return {"ok": True}
            if route == "term/close":
                t = app.terminals.pop(d.get("id", ""), None)
                if t:
                    t.close()
                return {"ok": True}
            if route == "nav/definition":
                return app.nav_definition(d.get("path", ""), d.get("content", ""), d.get("line", 1), d.get("col", 1))
            if route == "nav/references":
                return app.nav_references(d.get("path", ""), d.get("content", ""), d.get("line", 1), d.get("col", 1))
            if route == "nav/rename":
                return app.nav_rename(d.get("path", ""), d.get("content", ""), d.get("line", 1), d.get("col", 1),
                                      d.get("name", ""))
            if route == "nav/fixes":
                return app.nav_fixes(d.get("path", ""), d.get("content", ""))
            if route == "debug/start":
                return app.debug_start(d.get("path", ""), d.get("breakpoints", []))
            if route == "debug/poll":
                return app.debug_poll(d.get("id", ""), d.get("since", 0))
            if route == "debug/cmd":
                return app.debug_cmd(d.get("id", ""), {k: v for k, v in d.items() if k != "id"})
            if route == "debug/stop":
                return app.debug_stop(d.get("id", ""))
            if route == "git/status":
                return app.git_status()
            if route == "git/log":
                return app.git_log()
            if route == "git/diff":
                return app.git_diff(d.get("path", ""), bool(d.get("staged")))
            if route == "git/stage":
                return app.git_stage(d.get("paths", []))
            if route == "git/unstage":
                return app.git_unstage(d.get("paths", []))
            if route == "git/commit":
                return app.git_commit(d.get("message", ""))
            if route == "git/push":
                return app.git_push()
            if route == "git/pull":
                return app.git_pull()
            if route == "git/init":
                return app.git_init()
            if route == "agent/providers":
                return app.agent_providers()
            if route == "agent/models":
                return app.agent_models(d.get("provider", ""))
            if route == "agent/start":
                return app.agent_start(d.get("provider", ""), d.get("model", ""), d.get("mode", "review"),
                                       d.get("task", ""), d.get("budget"))
            if route == "agent/budget":
                return app.agent_budget(d.get("id", ""), d.get("budget"))
            if route == "ai/edit":
                return app.ai_edit(d.get("path", ""), d.get("text", ""), d.get("start", 0), d.get("end", 0),
                                   d.get("instruction", ""), d.get("provider", ""), d.get("model", ""))
            if route == "ai/complete":
                return app.ai_complete(d.get("path", ""), d.get("text", ""), d.get("offset", 0),
                                       d.get("provider", ""), d.get("model", ""))
            if route == "ai/usage":
                return app.ai_usage()
            if route == "preview/start":
                return app.preview_start(d.get("path", ""), d.get("mode", "app"))
            if route == "preview/stop":
                return app.preview_stop()
            if route == "preview/status":
                return app.preview_status()
            if route == "preview/list":
                return app.preview_list()
            if route == "preview/call":
                return app.preview_call(d.get("function", ""), d.get("args") or {}, d.get("user", ""), d.get("pin", ""))
            if route == "agent/send":
                return app.agent_send(d.get("id", ""), d.get("text", ""))
            if route == "agent/poll":
                return app.agent_poll(d.get("id", ""), d.get("since", 0))
            if route == "agent/list":
                return app.agent_list()
            if route == "agent/knowledge":
                return app.agent_knowledge()
            if route == "agent/changes":
                return app.agent_changes(d.get("id", ""))
            if route in ("agent/accept", "agent/reject"):
                return app.agent_review(d.get("id", ""), route.split("/")[1], d.get("path", ""), bool(d.get("force")))
            if route == "agent/decide":
                return app.agent_decide(d.get("id", ""), d.get("action", ""), bool(d.get("approve")))
            if route == "agent/stop":
                return app.agent_stop(d.get("id", ""))
            if route == "agent/close":
                return app.agent_close(d.get("id", ""))
            raise ApiError(404, "unknown API call")

        def _static(self, path):
            if path in ("/", ""):
                path = "/index.html"
            name = os.path.normpath(path.lstrip("/"))
            full = os.path.join(STATIC, name)
            if name.startswith("..") or not os.path.isfile(full):
                return self._send(404, b"not found", "text/plain")
            with open(full, "rb") as fh:
                body = fh.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, body, ctype)
    return H


IDLE_STOP = 300      # an app-mode Argon stops this many seconds after its window last spoke to it


def main(folder: str = ".", port: int = 7700, open_browser: bool = True, app_mode: bool = False) -> int:
    from . import launcher
    if app_mode:
        folder = launcher.prepare_folder(folder)
    root = os.path.abspath(folder)
    if not os.path.isdir(root):
        print(f"argon: {folder} is not a folder", file=sys.stderr)
        return 1
    if app_mode:
        url = launcher.find_running(root)
        if url:                              # already open for this folder: just show it again
            print(f"Argon is already running for {root}:\n  {url}")
            launcher.open_window(url)
            return 0
    app = Argon(root)
    server = None
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app))
            port = p
            break
        except OSError:
            continue
    if server is None:
        print(f"argon: no free port from {port}", file=sys.stderr)
        return 1
    server.daemon_threads = True
    url = f"http://127.0.0.1:{port}/#token={app.token}"
    print(f"Argon {__version__}: the Pulse IDE")
    print(f"Project: {root}")
    print(f"\n  Open this address in your browser:\n  {url}\n")
    if app_mode:
        launcher.write_state(root, port, app.token)
        print(f"Argon stops by itself {IDLE_STOP // 60} minutes after you close its window.")

        def watchdog():
            while not app.stopping.wait(min(15, IDLE_STOP / 3)):
                if time.time() - app.last_seen > IDLE_STOP:
                    server.shutdown()
                    return
        threading.Thread(target=watchdog, daemon=True).start()
    else:
        print("Keep this window open while you use Argon. Press Ctrl+C here to stop it.")
    if open_browser:
        launcher.open_window(url)
    app.last_seen = time.time()              # the idle clock starts now, not while starting up
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArgon stopped.")
    finally:
        app.stopping.set()
        if app_mode:
            launcher.clear_state(root, app.token)
        for t in app.terminals.values():
            t.close()
        app.preview_stop()
        shutil.rmtree(app.bin, ignore_errors=True)
    return 0


def cli(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="argon", description="Argon: the Pulse IDE (opens in your browser)")
    ap.add_argument("folder", nargs="?", default=".", help="project folder (default: this folder)")
    ap.add_argument("--port", type=int, default=7700)
    ap.add_argument("--no-browser", action="store_true", help="don't try to open a browser")
    add_app_flags(ap)
    ns = ap.parse_args(argv)
    return run_cli(ns)


def add_app_flags(ap) -> None:
    ap.add_argument("--app", action="store_true",
                    help="open as an app window, reusing a running Argon; stops when its window is closed")
    ap.add_argument("--install", action="store_true",
                    help="add Argon to your desktop and app menu (folder: ~/Pulse Projects unless given)")
    ap.add_argument("--uninstall", action="store_true", help="remove the shortcuts --install made")


def run_cli(ns) -> int:
    from . import launcher
    folder = ns.folder
    if ns.install:
        try:
            made = launcher.install(None if folder in (None, ".") else folder)
        except OSError as e:
            print(f"argon: {e}", file=sys.stderr)
            return 1
        where = {"Windows": "on your desktop and in the Start menu", "Darwin": "in Applications (Launchpad)",
                 "Termux": "in the Termux:Widget list (add the Termux:Widget to your home screen)"}
        print(f"Argon is installed {where.get(launcher.system(), 'in your app menu and on your desktop')}."
              if made else "Nothing was made.")
        return 0 if made else 1
    if ns.uninstall:
        gone = launcher.uninstall()
        print("Argon's shortcuts are removed; your projects are untouched." if gone else "No shortcuts were found.")
        return 0
    if ns.app and folder in (None, "."):
        folder = launcher.default_folder() if not os.path.isfile(os.path.join(os.getcwd(), "pulse.json")) else "."
    return main(folder, ns.port, not ns.no_browser, app_mode=ns.app)


if __name__ == "__main__":
    sys.exit(cli())
