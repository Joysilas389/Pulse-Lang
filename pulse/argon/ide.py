"""Argon's code navigation, debugger and Git support.

Kept apart from server.py so each part stays small. `Argon` (in server.py) mixes these in; each
mixin uses only `self.root`, `self.path()`, `self.rel()` and `self.env()` from it.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time

from ..lang import Analysis, apply_edits, norm


class ApiProblem(Exception):
    """Raised for a request the user can fix; server.py turns it into an error reply."""


# ---- go to definition, find uses, rename, quick fixes ---------------------------------
class NavMixin:
    def _analysis(self, rel: str, content: str) -> Analysis:
        p = self.path(rel, must_exist=False)
        an = Analysis(content, p)
        good = self.__dict__.setdefault("_good_analysis", {})
        if an.prog is not None:
            good[norm(p)] = an
            return an
        return good.get(norm(p), an)          # the last version that could be read

    def _loc(self, loc, an: Analysis | None = None) -> dict:
        try:
            f = self.rel(loc.file)
        except ValueError:
            f = loc.file
        text = ""
        if an is not None:
            lines = an.lines(loc.file)
            if 1 <= loc.line <= len(lines):
                text = lines[loc.line - 1].strip()
        outside = f.startswith("..") or os.path.isabs(f)
        return {"file": f, "line": loc.line, "col": loc.col, "end": loc.col + loc.length, "text": text,
                "outside": outside}

    def nav_definition(self, rel: str, content: str, line: int, col: int) -> dict:
        an = self._analysis(rel, content)
        p = self.path(rel, must_exist=False)
        loc = an.definition(p, int(line), int(col))
        if loc is None:
            sym_hit = an.at(p, int(line), int(col))
            if sym_hit is not None:
                return {"error": "this is built into Pulse, so it has no definition in your code"}
            return {"error": "put the cursor on a name to go to where it is defined"}
        return {"loc": self._loc(loc, an)}

    def nav_references(self, rel: str, content: str, line: int, col: int) -> dict:
        an = self._analysis(rel, content)
        p = self.path(rel, must_exist=False)
        sym = an.symbol_at(p, int(line), int(col))
        refs = an.references(p, int(line), int(col), include_decl=True)
        if not refs:
            return {"error": "put the cursor on a name to find where it is used"}
        name = sym.name if sym else ""
        decl = sym.decl if sym else None
        out = []
        for r in refs:
            d = self._loc(r, an)
            d["decl"] = decl is not None and r == decl
            out.append(d)
        return {"name": name, "kind": sym.kind if sym else "", "refs": out}

    def nav_rename(self, rel: str, content: str, line: int, col: int, new_name: str) -> dict:
        """The new text of every file the rename changes. The page updates open tabs itself and
        saves the files that are not open."""
        p = self.path(rel, must_exist=False)
        an = Analysis(content, p)
        if an.prog is None:
            return {"error": "fix the syntax errors first: rename needs code that can be read"}
        res = an.rename(p, int(line), int(col), str(new_name or "").strip())
        if "error" in res:
            return res
        files = {}
        for file, locs in res["edits"].items():
            target = self._loc(locs[0])["file"]
            if target.startswith("..") or os.path.isabs(target):
                return {"error": f"'{res['name']}' is also used in {file}, outside this project folder"}
            text = content if file == norm(p) else an.text(file)
            files[target] = apply_edits(text, locs, new_name)
        count = sum(len(v) for v in res["edits"].values())
        return {"name": res["name"], "new": new_name, "kind": res["kind"], "files": files, "count": count}

    def nav_fixes(self, rel: str, content: str) -> dict:
        """Every problem in this file, each with the quick fixes Pulse can apply for it."""
        p = self.path(rel, must_exist=False)
        an = Analysis(content, p)
        out = []
        for d in an.diagnostics:
            if norm(d.file) != norm(p):
                continue
            fixes = [fx.as_dict() for fx in an.quick_fixes(d)]
            for fx in fixes:
                fx["file"] = rel
            out.append({"kind": d.kind, "message": d.message, "line": d.line, "col": d.col,
                        "severity": getattr(d, "severity", "error"), "fixes": fixes})
        return {"problems": out}


# ---- debugger -------------------------------------------------------------------------
class DebugSession:
    """`pulse debug FILE --json` in a child process; events are kept for the page to poll."""

    def __init__(self, path: str, cwd: str, env: dict, breakpoints: list):
        argv = [sys.executable, "-m", "pulse", "debug", path, "--json"]
        for b in breakpoints:
            argv += ["-b", str(int(b))]
        self.events: list = []
        self.lock = threading.Lock()
        self.closed = False
        self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                     bufsize=1)
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _add(self, ev: dict) -> None:
        with self.lock:
            self.events.append(ev)

    def _read_out(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._add(json.loads(line))
            except ValueError:
                self._add({"event": "output", "text": line})
        self.proc.wait()
        if not any(e.get("event") == "exited" for e in self.events):
            self._add({"event": "exited", "code": self.proc.returncode})
        self.closed = True

    def _read_err(self):
        for line in self.proc.stderr:            # the program's print() output and Python errors
            self._add({"event": "output", "text": line.rstrip("\n")})

    def send(self, cmd: dict) -> None:
        if self.closed or self.proc.poll() is not None:
            raise ApiProblem("the debugger has stopped")
        try:
            self.proc.stdin.write(json.dumps(cmd) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            raise ApiProblem("the debugger has stopped")

    def read(self, since: int):
        with self.lock:
            return self.events[since:], len(self.events)

    def stop(self) -> None:
        if self.proc.poll() is None:
            try:
                self.send({"cmd": "stop"})
                self.proc.wait(timeout=2)
            except (ApiProblem, subprocess.TimeoutExpired):
                self.proc.kill()


class DebugMixin:
    DEBUG_COMMANDS = {"continue", "next", "step", "out", "stop", "pause", "breakpoints", "evaluate", "answer"}

    def debug_start(self, rel: str, breakpoints: list) -> dict:
        p = self.path(rel)
        sessions = self.__dict__.setdefault("_debug", {})
        for k in [k for k, s in sessions.items() if s.closed]:
            sessions.pop(k)
        for s in sessions.values():          # one debug session at a time keeps things simple
            s.stop()
        sessions.clear()
        did = secrets.token_hex(6)
        sessions[did] = DebugSession(p, os.path.dirname(p), self.env(), [int(b) for b in breakpoints or []])
        return {"id": did}

    def debug_session(self, did: str) -> DebugSession:
        s = self.__dict__.get("_debug", {}).get(did)
        if s is None:
            raise ApiProblem("that debug session has ended")
        return s

    def debug_poll(self, did: str, since: int) -> dict:
        s = self.debug_session(did)
        deadline = time.time() + 0.8
        while True:
            evs, total = s.read(int(since))
            if evs or s.closed or time.time() > deadline:
                return {"events": [self._debug_rel(e) for e in evs], "next": total, "closed": s.closed}
            time.sleep(0.05)

    def _debug_rel(self, ev: dict) -> dict:
        """Project-relative file names, so the page can open them."""
        def rel(f):
            if not f or not os.path.isabs(f):
                return f
            r = self.rel(os.path.realpath(f))
            return f if r.startswith("..") else r
        ev = dict(ev)
        if "file" in ev:
            ev["file"] = rel(ev["file"])
        if "frames" in ev:
            ev["frames"] = [dict(fr, file=rel(fr.get("file"))) for fr in ev["frames"]]
        return ev

    def debug_cmd(self, did: str, cmd: dict) -> dict:
        if cmd.get("cmd") not in self.DEBUG_COMMANDS:
            raise ApiProblem("unknown debugger command")
        if cmd.get("cmd") == "breakpoints" and cmd.get("file"):
            cmd = dict(cmd, file=self.path(cmd["file"]))
        self.debug_session(did).send(cmd)
        return {"ok": True}

    def debug_stop(self, did: str) -> dict:
        s = self.__dict__.get("_debug", {}).pop(did, None)
        if s:
            s.stop()
        return {"ok": True}


# ---- Git ------------------------------------------------------------------------------
GIT_TIMEOUT = 20
GIT_NET_TIMEOUT = 90


class GitMixin:
    def _git(self, *args, timeout=GIT_TIMEOUT, check=True) -> subprocess.CompletedProcess:
        git = shutil.which("git")
        if git is None:
            raise ApiProblem("Git is not installed. In Termux run: pkg install git")
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"        # never wait for a password nobody can type
        env["GIT_ASKPASS"] = ""
        env["SSH_ASKPASS"] = ""
        env["LC_ALL"] = "C"
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        try:
            r = subprocess.run([git, *args], cwd=self.root, env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ApiProblem(f"git {args[0]} took too long and was stopped")
        if check and r.returncode != 0:
            raise ApiProblem(self._git_message(args[0], (r.stderr or r.stdout).strip()))
        return r

    @staticmethod
    def _git_message(what: str, err: str) -> str:
        low = err.lower()
        if "please tell me who you are" in low or "user.email" in low:
            return ("Git needs your name and email before the first commit. In the terminal run:\n"
                    '  git config --global user.name "Your Name"\n'
                    '  git config --global user.email "you@example.com"')
        if "could not read username" in low or "authentication failed" in low or "terminal prompts disabled" in low:
            return ("Git needs a login for this. Argon never asks for passwords. Set up a credential helper or "
                    "SSH key in the terminal, or run the same git command there once.")
        if "permission denied (publickey)" in low:
            return "Your SSH key was refused. Check it is added to your GitHub account."
        if "no upstream" in low or "has no upstream branch" in low:
            return "This branch has no remote branch yet. Push once to create it."
        if "nothing to commit" in low:
            return "Nothing to commit: stage some changes first."
        if "not a git repository" in low:
            return "This folder is not a Git repository yet."
        return err or f"git {what} failed"

    def _repo_top(self) -> str | None:
        r = self._git("rev-parse", "--show-toplevel", check=False)
        return os.path.realpath(r.stdout.strip()) if r.returncode == 0 else None

    def _git_paths(self, paths) -> list:
        if not isinstance(paths, list) or not paths:
            raise ApiProblem("choose at least one file")
        return [self.rel(self.path(p, must_exist=False)) for p in paths]

    def git_status(self) -> dict:
        top = self._repo_top()
        if top is None:
            return {"repo": False}
        r = self._git("status", "--porcelain=v1", "-b", "-z", "--untracked-files=all", "--", ".")
        parts = r.stdout.split("\0")
        branch, ahead, behind, upstream = "", 0, 0, None
        files = []
        i = 0
        while i < len(parts):
            item = parts[i]
            i += 1
            if not item:
                continue
            if item.startswith("## "):
                head = item[3:]
                for pre in ("No commits yet on ", "Initial commit on "):
                    if head.startswith(pre):
                        head = head[len(pre):]
                if "..." in head:
                    branch, rest = head.split("...", 1)
                    upstream = rest.split(" ")[0]
                else:
                    branch = head.split(" ")[0]
                for word, n in (("ahead ", "a"), ("behind ", "b")):
                    j = head.find(word)
                    if j >= 0:
                        num = int("".join(ch for ch in head[j + len(word):].split(",")[0].split("]")[0] if ch.isdigit()) or 0)
                        if n == "a":
                            ahead = num
                        else:
                            behind = num
                continue
            x, y, path = item[0], item[1], item[3:]
            orig = None
            if x in "RC":
                orig = parts[i]
                i += 1
            full = os.path.join(top, path)
            rel = self.rel(os.path.realpath(full)) if os.path.exists(full) else os.path.relpath(full, self.root).replace(os.sep, "/")
            files.append({"path": rel, "index": x, "work": y, "staged": x not in " ?", "changed": y != " ",
                          "untracked": x == "?", "orig": orig})
        remotes = [ln for ln in self._git("remote", check=False).stdout.split() if ln]
        return {"repo": True, "branch": branch, "upstream": upstream, "ahead": ahead, "behind": behind,
                "files": files, "remotes": remotes}

    def git_diff(self, path: str, staged: bool) -> dict:
        rel = self._git_paths([path])[0]
        if staged:
            r = self._git("diff", "--cached", "--no-color", "--", rel, check=False)
        else:
            r = self._git("diff", "--no-color", "--", rel, check=False)
            if not r.stdout:
                tracked = self._git("ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0
                if not tracked and os.path.isfile(self.path(rel)):
                    r = self._git("diff", "--no-index", "--no-color", "--", os.devnull, rel, check=False)
        return {"path": rel, "staged": bool(staged), "diff": r.stdout[:400_000]}

    def git_stage(self, paths) -> dict:
        self._git("add", "-A", "--", *self._git_paths(paths))
        return self.git_status()

    def git_unstage(self, paths) -> dict:
        rels = self._git_paths(paths)
        r = self._git("restore", "--staged", "--", *rels, check=False)
        if r.returncode != 0:                      # no commits yet, or an old Git
            self._git("rm", "--cached", "-r", "-q", "--", *rels)
        return self.git_status()

    def git_commit(self, message: str) -> dict:
        message = (message or "").strip()
        if not message:
            raise ApiProblem("write a commit message first")
        self._git("commit", "-m", message)
        head = self._git("log", "-1", "--pretty=format:%h %s").stdout.strip()
        return {"committed": head, "status": self.git_status()}

    def git_push(self) -> dict:
        st = self.git_status()
        if not st.get("repo"):
            raise ApiProblem("This folder is not a Git repository yet.")
        if not st["remotes"]:
            raise ApiProblem("There is no remote to push to. Add one in the terminal: git remote add origin URL")
        if st["upstream"]:
            r = self._git("push", timeout=GIT_NET_TIMEOUT)
        else:
            r = self._git("push", "-u", st["remotes"][0] if "origin" not in st["remotes"] else "origin", "HEAD",
                          timeout=GIT_NET_TIMEOUT)
        return {"output": (r.stderr + r.stdout).strip(), "status": self.git_status()}

    def git_pull(self) -> dict:
        r = self._git("pull", "--ff-only", timeout=GIT_NET_TIMEOUT)
        return {"output": (r.stdout + r.stderr).strip(), "status": self.git_status()}

    def git_log(self) -> dict:
        if self._repo_top() is None:
            return {"commits": []}
        r = self._git("log", "-n", "30", "--pretty=format:%h%x1f%an%x1f%ar%x1f%s", check=False)
        commits = []
        for ln in r.stdout.splitlines():
            bits = ln.split("\x1f")
            if len(bits) == 4:
                commits.append({"hash": bits[0], "author": bits[1], "when": bits[2], "subject": bits[3]})
        return {"commits": commits}

    def git_init(self) -> dict:
        if self._repo_top() is not None:
            raise ApiProblem("This folder is already a Git repository.")
        self._git("init", "-q")
        return self.git_status()
