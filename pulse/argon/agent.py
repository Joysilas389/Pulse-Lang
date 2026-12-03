"""Argon's coding agent: an AI model that writes Pulse, and only Pulse.

How it stays safe:
  * It works in a private copy of the project (a "shadow" folder). Nothing it writes touches your
    files until you accept the change, file by file (or, in auto mode, only changes that pass
    every Pulse check are applied for you).
  * It can only write Pulse files (.pulse), library manifests (pulse-lib.json, pulse.json) and
    Markdown. Every .pulse file it writes is checked by Pulse at once; the errors go back to the
    model and are shown next to the change.
  * Its tools are Pulse's own: check, test, simulate (nothing real is touched), debug, format,
    and the library commands. It has no shell.
  * Installing or removing libraries, publishing, retiring and Git commits are actions you
    approve (installs may run by themselves in auto mode; the rest always ask).
  * API keys come from the environment only (see pulse/llm.py).
"""
from __future__ import annotations

import difflib
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from ..llm import LLMError, Tool, cost_of, make_provider, price_of

PULSE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".mypy_cache", ".pytest_cache", ".argon"}
COPY_EXT = (".pulse", ".md", ".json", ".csv", ".txt")
MAX_COPY = 1_000_000
MAX_ROUNDS = 80
MAX_SESSIONS = 8
WRITABLE_NAMES = ("pulse-lib.json", "pulse.json")
KNOWLEDGE_FILES = ("PULSE.md", "AGENTS.md")


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def system_prompt(project_name: str, knowledge: str | None) -> str:
    cheat = _read(os.path.join(PULSE_ROOT, "docs", "guide", "24-cheat-sheet.md")) or ""
    libs = _read(os.path.join(PULSE_ROOT, "docs", "LIBRARIES.md")) or ""
    libs = libs[libs.find("## Writing a library"):] if "## Writing a library" in libs else ""
    parts = [f"""You are the coding agent inside Argon, the IDE for Pulse, a programming language for medicine.
You help the user build software for the project "{project_name}" by writing Pulse code.

Rules you must follow:
- Write Pulse only. You can create and edit .pulse files, Markdown (.md) and the manifests
  pulse-lib.json and pulse.json. You cannot write other languages, and you have no shell.
- Pulse checks units, patient-data privacy (confidential fields) and AI safety before running.
  Every .pulse file you write is checked at once and the result comes back to you: fix every
  error before you finish. Warnings deserve a look too.
- Prove your work: write `test` blocks (in a *_test.pulse file that imports the code), run them
  with run_tests, and use simulate to see what a program prints. Use debug to inspect values
  when something is wrong.
- Web apps: for a program that uses form()/choose()/confirm() (run with `pulse app`) or has
  `api function`s (run with `pulse serve`), use preview to start the real server and look at
  what users see: the page and its answers, or real API calls and their JSON replies.
- Never print, save or send confidential patient data; use pseudonymize(), deidentify() or
  declassify(value, reason: ...) only where the user's task really needs it.
- Medical content must be accurate. Name the guideline or source in a /// comment when you
  encode a clinical rule, and say in your summary what a clinician should double-check.
- For a task with more than two steps, call update_plan first, then keep it current. The user
  can comment on the plan; follow their comments.
- Read files before you change them. Prefer edit_file for small changes and write_file for new
  files or rewrites.
- Libraries: make one with library_new (it goes in libs/NAME/), keep the main file to
  declarations only (functions, classes, enums, const, agents), give it tests and a README,
  then check it with library_check. Installing, removing, publishing and retiring libraries are
  actions the user approves; ask for them only when the task needs them.
- Your changes go to a private copy of the project. The user reviews each changed file as a
  diff and accepts or rejects it. When you are done, call finish with a short walkthrough:
  what you changed, how you tested it, and anything the user must check or decide.
- Other agents may be working on the same project at the same time, each in its own copy.
  Keep your changes to what your task needs, so they are easy to review side by side.
- If you learn something lasting about this project (a convention, a decision the user made,
  a pitfall), propose adding it to PULSE.md, the project knowledge file every agent reads.
  Keep it short and factual; the user reviews it like any other change.
- Be brief in your messages to the user: they read them on a phone.""",
             "# Pulse cheat sheet\n\n" + cheat, "# Writing a Pulse library\n\n" + libs]
    if knowledge:
        parts.append("# Project knowledge (written by the user for you; follow it)\n\n" + knowledge[:20000])
    return "\n\n".join(p for p in parts if p.strip())


def _schema(props: dict, required: list) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
TOOLS = [
    Tool("list_files", "List the project's files (Pulse files, Markdown, manifests and data).", _schema({}, [])),
    Tool("read_file", "Read a file of the project. Lines are numbered for reference; the numbers are not part of the file.",
         _schema({"path": S}, ["path"])),
    Tool("search", "Find lines containing some text in the project's files.", _schema({"text": S}, ["text"])),
    Tool("write_file", "Create or replace a whole file (.pulse, .md, pulse-lib.json or pulse.json). A .pulse file is "
         "checked by Pulse at once and the result is returned.", _schema({"path": S, "content": S}, ["path", "content"])),
    Tool("edit_file", "Replace one exact piece of text in a file with new text. old_text must appear exactly once.",
         _schema({"path": S, "old_text": S, "new_text": S}, ["path", "old_text", "new_text"])),
    Tool("delete_file", "Delete a file you or the user no longer need (.pulse or .md).", _schema({"path": S}, ["path"])),
    Tool("check", "Check a .pulse file with every Pulse check (units, privacy, safety) without running it.",
         _schema({"path": S}, ["path"])),
    Tool("run_tests", "Run the test blocks of a .pulse file (usually a *_test.pulse file).", _schema({"path": S}, ["path"])),
    Tool("simulate", "Run a .pulse program safely: files go to a throwaway folder, nothing is sent, AI answers are "
         "not asked. Returns what it prints, alerts, doses and errors.", _schema({"path": S}, ["path"])),
    Tool("debug", "Run a .pulse program until it reaches `line`, then return the variables there and the values of "
         "the given expressions.", _schema({"path": S, "line": {"type": "integer"},
                                            "expressions": {"type": "array", "items": S}}, ["path", "line", "expressions"])),
    Tool("preview", "Start the real web server for a .pulse program and use it like a user. mode 'app' (pulse app: "
         "a page with forms): give `answers` in order, one per question the page asks (an object of field: value "
         "for a form, the option text for a choice, {\"approve\": true} for a review); you get each page as text. "
         "mode 'api' (pulse serve): give `calls` [{\"function\": NAME, \"args\": {...}}]; you get the list of api "
         "functions and each JSON reply. AI models are never called; consult() answers come from `mock` (a JSON "
         "answers file of the project) if given.",
         _schema({"path": S, "mode": {"type": "string", "enum": ["app", "api"]},
                  "answers": {"type": "array", "items": {}}, "calls": {"type": "array", "items": {"type": "object"}},
                  "mock": S}, ["path", "mode"])),
    Tool("format", "Tidy a .pulse file's layout with pulse fmt (the meaning never changes).", _schema({"path": S}, ["path"])),
    Tool("read_docs", "Read Pulse documentation. topic: 'index' for the list, or a page such as 'guide/16-agents', "
         "'api/text', 'reference/types', 'LIBRARIES'.", _schema({"topic": S}, ["topic"])),
    Tool("update_plan", "Show the user your plan as a task list and keep it up to date.",
         _schema({"steps": {"type": "array", "items": _schema({"text": S, "status": {"type": "string", "enum": ["todo", "doing", "done"]}},
                                                                ["text", "status"])}}, ["steps"])),
    Tool("library_new", "Create a starter library in libs/NAME/ (pulse-lib.json, NAME.pulse, NAME_test.pulse, README.md). "
         "NAME: lower-case letters, digits and _.", _schema({"name": S, "description": S}, ["name", "description"])),
    Tool("library_check", "Check a library folder is ready to install or publish: it compiles, only declares things, and "
         "its tests pass.", _schema({"folder": S}, ["folder"])),
    Tool("library_install", "Ask the user to install a library into the project: a registry name (name or name@1.0.0) "
         "or a folder of this project such as libs/apgar.", _schema({"spec": S}, ["spec"])),
    Tool("library_remove", "Ask the user to uninstall a library from the project.", _schema({"name": S}, ["name"])),
    Tool("library_publish", "Ask the user to publish a library folder (e.g. libs/apgar) to the registry. Its files must "
         "be accepted by the user first.", _schema({"folder": S}, ["folder"])),
    Tool("library_retire", "Ask the user to retire a library version (name@1.0.0) or a whole library (name) in the "
         "registry, so new installs skip it.", _schema({"spec": S, "reason": S, "replacement": S}, ["spec", "reason", "replacement"])),
    Tool("git_status", "Show the project's Git status: branch and changed files (of accepted changes).", _schema({}, [])),
    Tool("git_commit", "Ask the user to commit the accepted changes with this message.", _schema({"message": S}, ["message"])),
    Tool("finish", "End your work on this request with a short walkthrough for the user: what changed, how it was "
         "tested, and what they should check.", _schema({"summary": S}, ["summary"])),
]


THREADS = sys.platform != "emscripten"      # the browser (Pyodide) can't start threads


class AgentStop(Exception):
    pass


class AgentSession:
    def __init__(self, app, provider: str, model: str | None, mode: str = "review", conv=None, title: str = "",
                 budget: float | None = None):
        self.app = app
        self.provider = provider
        self.usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        self.cost = 0.0
        self.budget = budget if budget and budget > 0 else None
        self.id = secrets.token_hex(6)
        self.title = title or "Agent"
        self.created = time.time()
        self.last_text = ""
        self.last_error = ""
        self.finished = False
        self.mode = "auto" if mode == "auto" else "review"
        self.events: list = []
        self.lock = threading.RLock()
        self.inbox: queue.Queue = queue.Queue()
        self.stop_flag = threading.Event()
        self.closed = False
        self.busy = False
        self.decisions: dict = {}          # id -> {"event", "approved", ...}
        self.changes: dict = {}            # rel -> {"status", "kind", "checker"}
        self.plan: list = []
        self.base: dict = {}               # rel -> project text when copied (None: did not exist)
        self.shadow = tempfile.mkdtemp(prefix="argon-agent-")
        self._copy_project()
        prov = make_provider(provider, model) if conv is None else None
        self.label = prov.label if prov else "scripted"
        self.price = price_of(provider, getattr(prov, "model", "") or (model or ""))
        knowledge = next((t for t in (_read(os.path.join(app.root, k)) for k in KNOWLEDGE_FILES) if t), None)
        self.conv = conv or prov.conversation(system_prompt(os.path.basename(app.root), knowledge), TOOLS)
        self.web = not THREADS            # in the browser: no threads, the answers arrive as callbacks
        self._gen = None
        self._answers: dict = {}          # browser: (kind, title) -> the user's answer, for the retried tool call
        if THREADS:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    # ---- the shadow copy --------------------------------------------------------------
    def _copy_project(self) -> None:
        root = self.app.root
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
            for f in files:
                full = os.path.join(d, f)
                if not f.endswith(COPY_EXT) or os.path.getsize(full) > MAX_COPY:
                    continue
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                target = os.path.join(self.shadow, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(full, target)
                self.base[rel] = _read(full)

    def _sync_from_project(self, sub: str) -> None:
        """Copy a part of the real project (pulse_modules, pulse.json) back into the shadow."""
        src = os.path.join(self.app.root, sub)
        dst = os.path.join(self.shadow, sub)
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".*"))
        elif os.path.isfile(src):
            shutil.copyfile(src, dst)
        elif os.path.exists(dst):
            os.remove(dst)

    def spath(self, rel: str, must_exist: bool = False) -> tuple:
        """(rel, full shadow path) for a path the model gave; refuses anything outside the project."""
        if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
            raise ToolProblem("give a file path, e.g. ward.pulse")
        rel = rel.strip().replace("\\", "/").lstrip("/")
        while rel.startswith("./"):
            rel = rel[2:]
        full = os.path.realpath(os.path.join(self.shadow, *rel.split("/")))
        top = os.path.realpath(self.shadow)
        if full != top and not full.startswith(top + os.sep):
            raise ToolProblem("that path is outside the project")
        if must_exist and not os.path.exists(full):
            raise ToolProblem(f"{rel} does not exist. Use list_files to see the files")
        return os.path.relpath(full, top).replace(os.sep, "/"), full

    @staticmethod
    def writable(rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return rel.endswith((".pulse", ".md")) or name in WRITABLE_NAMES

    # ---- events -----------------------------------------------------------------------
    def emit(self, ev: dict) -> None:
        with self.lock:
            ev["n"] = len(self.events)
            ev["t"] = time.time()
            self.events.append(ev)
            if ev["type"] == "assistant":
                self.last_text = ev["text"]
            elif ev["type"] == "error":
                self.last_error = ev["text"]
            elif ev["type"] == "user":
                self.last_error, self.finished = "", False
            elif ev["type"] == "artifact" and ev.get("kind") == "walkthrough":
                self.finished = True
                self.last_text = ev.get("text", "")

    def summary(self) -> dict:
        """One line for the Agent Manager."""
        with self.lock:
            waiting = [{"id": i, "title": e["title"]} for i, e in
                       ((ev["id"], ev) for ev in self.events if ev["type"] == "action")
                       if i in self.decisions and not self.decisions[i]["event"].is_set()]
            pending = [p for p, c in self.changes.items() if c["status"] == "pending"]
            errors = sum(1 for p in pending if self.changes[p]["checker"]["errors"])
            if waiting:
                state = "waiting"
            elif self.busy:
                state = "working"
            elif self.last_error:
                state = "error"
            elif self.finished:
                state = "done"
            else:
                state = "idle"
            plan_done = sum(1 for st in self.plan if st["status"] == "done")
            return {"id": self.id, "title": self.title, "label": self.label, "mode": self.mode, "state": state,
                    "waiting": waiting, "pending": len(pending), "pending_errors": errors,
                    "accepted": sum(1 for c in self.changes.values() if c["status"] == "accepted"),
                    "plan": [plan_done, len(self.plan)], "last": (self.last_error or self.last_text)[:300],
                    "spend": self.spend(),
                    "created": self.created, "files": sorted(pending)[:20]}

    def read(self, since: int):
        with self.lock:
            return self.events[since:], len(self.events)

    # ---- the conversation loop ------------------------------------------------------------
    def send(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.emit({"type": "user", "text": text})
        self.inbox.put(text)
        self.kick()

    def kick(self) -> None:
        """In the browser, start the next message now (on a computer the thread picks it up)."""
        if self.web and self._gen is None and not self.closed:
            try:
                text = self.inbox.get_nowait()
            except queue.Empty:
                return
            self._begin()
            self._gen = self._turn(text)
            self._advance(lambda: next(self._gen))

    def _loop(self) -> None:
        while not self.closed:
            try:
                text = self.inbox.get(timeout=0.5)
            except queue.Empty:
                continue
            self._begin()
            try:
                g = self._turn(text)
                next(g)
                while True:              # the turn waits at each model call: make it here
                    g.send(self.conv.step())
            except StopIteration:
                pass
            except Exception as e:        # noqa: BLE001  (reported, never left hanging)
                self._failed(e)
            finally:
                self._end()

    def _begin(self) -> None:
        self.stop_flag.clear()
        self.busy = True
        self.emit({"type": "status", "state": "working"})

    def _end(self) -> None:
        self.busy = False
        self.emit({"type": "status", "state": "idle"})

    def _failed(self, e: Exception) -> None:
        if isinstance(e, AgentStop):
            self.emit({"type": "note", "text": "Stopped."})
        elif isinstance(e, LLMError):
            self.emit({"type": "error", "text": str(e)})
        else:                             # never let the page hang on a bug
            self.emit({"type": "error", "text": f"the agent hit a problem: {type(e).__name__}: {e}"})

    # ---- the browser: one model call at a time, answered by a callback ---------------------------
    def _advance(self, resume) -> None:
        """Run the turn until it needs the model, then send the request and return at once."""
        from .. import llm
        try:
            resume()
            while not hasattr(self.conv, "request"):          # scripted answers: no network
                self._gen.send(self.conv.step())
            url, headers, data = self.conv.request()
        except StopIteration:
            return self._web_done()
        except Exception as e:  # noqa: BLE001
            self._failed(e)
            return self._web_done()
        llm.browser_fetch(url, headers, data, "POST", self._answered)

    def _answered(self, status: int, text: str) -> None:
        if self._gen is None:
            return
        if self.closed:
            self._gen = None
            return

        def resume():
            if not status:
                raise LLMError(text or "could not reach the model service")
            self._check_stop()
            self._gen.send(self.conv.take(status, text))
        self._advance(resume)

    def _web_done(self) -> None:
        self._gen = None
        self._end()
        self.kick()

    def _turn(self, text: str):
        """One message from the user, to the end of the model's work. A generator: it stops at
        each model call (`turn = yield`), and whoever drives it makes the call."""
        self.conv.add_user(text)
        for _ in range(MAX_ROUNDS):
            self._check_stop()
            if self.budget is not None and self.price is not None and self.cost >= self.budget:
                self.emit({"type": "limit", "cost": round(self.cost, 4), "budget": self.budget,
                           "text": f"Spending limit reached: ${self.cost:.2f} of ${self.budget:.2f}. "
                                   "Raise the limit to let it continue."})
                self.last_error = f"Spending limit reached (${self.budget:.2f})"
                return
            turn = yield
            self._count(turn.usage)
            self._check_stop()
            if turn.text:
                self.emit({"type": "assistant", "text": turn.text})
            if turn.stop == "refusal":
                self.emit({"type": "error", "text": "The model declined this request."})
                return
            if not turn.calls:
                if turn.stop == "length":
                    self.conv.add_user("Your reply was cut off. Continue; write big files in several smaller edits.")
                    continue
                return
            results, finished = [], False
            for call in turn.calls:
                self._check_stop()
                text_out, is_error = self._run_tool(call)
                results.append((call.id, text_out, is_error))
                finished = finished or (call.name == "finish" and not is_error)
            self.conv.add_results(results)
            notes = self._drain_inbox()
            if notes:
                self.conv.add_user("Messages from the user while you were working:\n" + "\n".join(notes))
                finished = False
            if finished:
                return
        self.emit({"type": "error", "text": f"Stopped after {MAX_ROUNDS} steps. Send a message to let it continue."})

    def _count(self, usage: dict) -> None:
        if not usage:
            return
        with self.lock:
            for k in self.usage:
                self.usage[k] += int(usage.get(k, 0) or 0)
            c = cost_of(self.usage, self.price)
            self.cost = c if c is not None else 0.0
        self.emit({"type": "usage", **self.spend()})

    def spend(self) -> dict:
        """Tokens used so far and what they cost (None when the price of the model is unknown)."""
        u = self.usage
        return {"tokens": u["input"] + u["output"] + u["cache_read"] + u["cache_write"], "input": u["input"],
                "output": u["output"], "cache_read": u["cache_read"], "cache_write": u["cache_write"],
                "cost": round(self.cost, 4) if self.price is not None else None, "budget": self.budget}

    def set_budget(self, budget) -> dict:
        try:
            b = float(budget) if budget not in (None, "") else None
        except (TypeError, ValueError):
            raise ToolProblem("the limit must be a number of dollars, e.g. 2.50")
        self.budget = b if b and b > 0 else None
        if self.last_error.startswith("Spending limit"):
            self.last_error = ""
        self.emit({"type": "usage", **self.spend()})
        return self.spend()

    def _drain_inbox(self) -> list:
        out = []
        while True:
            try:
                out.append(self.inbox.get_nowait())
            except queue.Empty:
                return out

    def _check_stop(self) -> None:
        if self.stop_flag.is_set():
            raise AgentStop()

    def stop(self) -> None:
        self.stop_flag.set()
        for d in self.decisions.values():
            d["event"].set()

    def close(self) -> None:
        self.stop()
        self.closed = True
        shutil.rmtree(self.shadow, ignore_errors=True)

    # ---- tools ------------------------------------------------------------------------
    def _run_tool(self, call) -> tuple:
        fn = getattr(self, "t_" + call.name, None)
        args = call.args if isinstance(call.args, dict) else {}
        shown = {k: (v if not isinstance(v, str) or len(v) < 120 else v[:117] + "...") for k, v in args.items()
                 if k not in ("content", "old_text", "new_text")}
        ev = {"type": "tool", "name": call.name, "args": shown, "state": "running"}
        self.emit(ev)
        if fn is None:
            out, err = f"there is no tool called {call.name}", True
        elif "_invalid_json" in args:
            out, err = "the arguments were not valid JSON; send them again", True
        else:
            try:
                out, err = fn(**args), False
            except ToolProblem as e:
                out, err = str(e), True
            except TypeError as e:
                out, err = f"wrong arguments for {call.name}: {e}", True
            except AgentStop:
                raise
            except Exception as e:
                out, err = f"{call.name} failed: {type(e).__name__}: {e}", True
        out = out if isinstance(out, str) else json.dumps(out)
        self.emit({"type": "tool_done", "name": call.name, "of": ev["n"], "ok": not err, "summary": out[:600]})
        return out[:60000], err

    def t_list_files(self) -> str:
        rows = []
        for d, dirs, files in os.walk(self.shadow):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(d, f), self.shadow).replace(os.sep, "/")
                if rel.startswith("pulse_modules/") and not rel.endswith((".pulse", "pulse-lib.json")):
                    continue
                rows.append(rel)
        return "\n".join(rows) if rows else "(the project is empty)"

    def t_read_file(self, path: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        text = _read(full)
        if text is None:
            raise ToolProblem(f"{rel} is not a text file")
        return "\n".join(f"{i:>4}| {ln}" for i, ln in enumerate(text.split("\n"), 1))

    def t_search(self, text: str) -> str:
        if not text:
            raise ToolProblem("give some text to search for")
        hits = []
        for d, dirs, files in os.walk(self.shadow):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for f in files:
                full = os.path.join(d, f)
                body = _read(full)
                if body is None:
                    continue
                rel = os.path.relpath(full, self.shadow).replace(os.sep, "/")
                for i, ln in enumerate(body.split("\n"), 1):
                    if text in ln:
                        hits.append(f"{rel}:{i}: {ln.strip()[:200]}")
                        if len(hits) >= 200:
                            return "\n".join(hits) + "\n(more not shown)"
        return "\n".join(hits) or "no matches"

    def _store(self, rel: str, full: str, content: str, kind: str | None = None) -> str:
        if not self.writable(rel):
            raise ToolProblem(f"{rel}: the agent writes Pulse only (.pulse), Markdown (.md), pulse-lib.json or pulse.json")
        if rel.startswith("pulse_modules/"):
            raise ToolProblem("pulse_modules holds installed libraries; change the library's own folder (libs/...) instead")
        if rel.endswith(".json"):
            try:
                json.loads(content)
            except ValueError as e:
                raise ToolProblem(f"{rel} is not valid JSON: {e}")
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        checker = self._checker(rel, full, content) if rel.endswith(".pulse") else {"errors": 0, "warnings": 0, "problems": []}
        self._record(rel, kind or ("add" if self.base.get(rel) is None else "edit"), checker)
        if not rel.endswith(".pulse"):
            return f"saved {rel}"
        if checker["errors"] or checker["warnings"]:
            lines = [f"saved {rel}. Pulse found {checker['errors']} error(s) and {checker['warnings']} warning(s):"]
            for p in checker["problems"][:25]:
                lines.append(f"  {p['severity']} line {p['line']}:{p['col']} {p['kind']}: {p['message']}"
                             + (f" ({p['hint']})" if p.get("hint") else ""))
            return "\n".join(lines)
        return f"saved {rel}: it passes every Pulse check"

    def _checker(self, rel: str, full: str, content: str) -> dict:
        from ..lang import Analysis
        try:
            an = Analysis(content, full)
        except RecursionError:
            return {"errors": 1, "warnings": 0, "problems": [{"severity": "error", "line": 1, "col": 1,
                                                                "kind": "SyntaxError", "message": "nested too deeply"}]}
        probs = []
        for d in an.diagnostics:
            f = d.file or full
            where = os.path.relpath(f, self.shadow).replace(os.sep, "/") if os.path.isabs(f) else f
            probs.append({"severity": getattr(d, "severity", "error"), "line": d.line, "col": d.col, "kind": d.kind,
                          "message": d.message, "hint": d.hint, "file": where})
        errors = sum(p["severity"] == "error" for p in probs)
        return {"errors": errors, "warnings": len(probs) - errors, "problems": probs}

    def _record(self, rel: str, kind: str, checker: dict) -> None:
        with self.lock:
            proj = os.path.join(self.app.root, *rel.split("/"))
            now = _read(os.path.join(self.shadow, *rel.split("/"))) if kind != "delete" else None
            current = _read(proj) if os.path.isfile(proj) else None
            if kind != "delete" and now == current:           # back to what the project has: no change
                self.changes.pop(rel, None)
                self.emit({"type": "change", "path": rel, "status": "none"})
                return
            self.changes[rel] = {"status": "pending", "kind": kind, "checker": checker}
        self.emit({"type": "change", "path": rel, "status": "pending", "kind": kind,
                   "errors": checker["errors"], "warnings": checker["warnings"]})
        if self.mode == "auto" and checker["errors"] == 0 and kind != "delete":
            r = self.accept(rel)
            if r.get("error"):
                self.emit({"type": "note", "text": f"Not applied automatically: {r['error']}"})

    def t_write_file(self, path: str, content: str) -> str:
        rel, full = self.spath(path)
        if os.path.isdir(full):
            raise ToolProblem(f"{rel} is a folder")
        return self._store(rel, full, content)

    def t_edit_file(self, path: str, old_text: str, new_text: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        text = _read(full)
        if text is None:
            raise ToolProblem(f"{rel} is not a text file")
        n = text.count(old_text) if old_text else 0
        if n == 0:
            raise ToolProblem(f"old_text was not found in {rel}. Read the file again and copy the text exactly")
        if n > 1:
            raise ToolProblem(f"old_text appears {n} times in {rel}; include more surrounding lines so it is unique")
        return self._store(rel, full, text.replace(old_text, new_text, 1))

    def t_delete_file(self, path: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        if not rel.endswith((".pulse", ".md")):
            raise ToolProblem("the agent may delete only .pulse and .md files")
        os.remove(full)
        if self.base.get(rel) is None and not os.path.exists(os.path.join(self.app.root, *rel.split("/"))):
            self.changes.pop(rel, None)                       # a file it made itself and never applied
            self.emit({"type": "change", "path": rel, "status": "none"})
            return f"deleted {rel}"
        self._record(rel, "delete", {"errors": 0, "warnings": 0, "problems": []})
        return f"deleted {rel} (the user will confirm)"

    def t_check(self, path: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        if not rel.endswith(".pulse"):
            raise ToolProblem("check works on .pulse files")
        c = self._checker(rel, full, _read(full) or "")
        if not c["problems"]:
            return f"{rel} passes every Pulse check"
        return "\n".join([f"{rel}: {c['errors']} error(s), {c['warnings']} warning(s)"] + [
            f"  {p['severity']} {p.get('file') or rel}:{p['line']}:{p['col']} {p['kind']}: {p['message']}"
            + (f" ({p['hint']})" if p.get("hint") else "") for p in c["problems"][:40]])

    def _pulse(self, args: list, cwd: str, timeout: int = 90, stdin: str | None = None) -> tuple:
        if self.web:                      # no processes in the browser: the same command, in this page
            from .webapp import run_cli
            return run_cli(args, cwd, stdin or "")
        env = self.app.env()
        try:
            r = subprocess.run([sys.executable, "-m", "pulse", *args], cwd=cwd, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout, input=stdin)
        except subprocess.TimeoutExpired:
            raise ToolProblem(f"stopped after {timeout} seconds (a loop that never ends?)")
        return r.returncode, (r.stdout + r.stderr)

    def t_run_tests(self, path: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        code, out = self._pulse(["test", full], os.path.dirname(full))
        out = out.replace(self.shadow + os.sep, "")
        self.emit({"type": "artifact", "kind": "tests", "path": rel, "ok": code == 0, "text": out[-4000:]})
        return f"exit code {code}\n{out[-20000:]}"

    def t_simulate(self, path: str) -> str:
        rel, full = self.spath(path, must_exist=True)
        if self.web:
            from .webapp import in_folder
            from .simulate import simulate
            with in_folder(os.path.dirname(full)):
                res = simulate(full, _read(full) or "")
            return self._simulation_text(rel, res)
        env = self.app.env()
        try:
            r = subprocess.run([sys.executable, "-m", "pulse.argon.simulate", full], input=(_read(full) or "").encode(),
                               capture_output=True, timeout=12, cwd=os.path.dirname(full), env=env)
        except subprocess.TimeoutExpired:
            raise ToolProblem("the simulation took over 12 seconds and was stopped (a loop that never ends?)")
        try:
            res = json.loads(r.stdout.decode("utf-8") or "{}")
        except ValueError:
            raise ToolProblem("the simulator failed")
        return self._simulation_text(rel, res)

    def _simulation_text(self, rel: str, res: dict) -> str:
        lines = [f"output ({len(res.get('output', []))} lines):"] + [f"  {x}" for x in res.get("output", [])[:200]]
        for key in ("alerts", "doses", "files"):
            if res.get(key):
                lines.append(f"{key}: {json.dumps(res[key])[:3000]}")
        for p in res.get("problems", []):
            lines.append(f"problem line {p.get('line')}: {p.get('kind')}: {p.get('message')}")
        if res.get("stopped"):
            s = res["stopped"]
            lines.append(f"stopped at line {s.get('line')}: {s.get('kind')}: {s.get('message')}")
        text = "\n".join(lines)
        self.emit({"type": "artifact", "kind": "simulation", "path": rel, "ok": not res.get("stopped") and not res.get("problems"),
                   "text": text[:4000]})
        return text

    def t_preview(self, path: str, mode: str = "app", answers: list | None = None, calls: list | None = None,
                  mock: str | None = None) -> str:
        from .preview import Preview, PreviewError, agent_env, walk_api, walk_app
        rel, full = self.spath(path, must_exist=True)
        mock_full = self.spath(mock, must_exist=True)[1] if mock else None
        if self.web and mode != "api":
            raise ToolProblem("in the browser only mode 'api' can be previewed; check a web page's questions "
                              "with simulate instead")
        try:
            if self.web:
                from .webapp import WebPreview
                pv = WebPreview(self.shadow, rel, mode)
            else:
                pv = Preview(self.shadow, rel, mode, agent_env(self.app.env()), mock=mock_full)
        except PreviewError as e:
            text = f"the {mode} did not start:\n{e}"
            self.emit({"type": "artifact", "kind": "preview", "path": rel, "ok": False, "text": text[:4000]})
            return text
        try:
            text = walk_app(pv, answers or []) if mode == "app" else walk_api(pv, calls or [])
        except PreviewError as e:
            text = str(e)
        finally:
            pv.stop()
        text = text.replace(self.shadow + os.sep, "")
        bad = "HTTP 5" in text or "Stopped by Pulse" in text
        self.emit({"type": "artifact", "kind": "preview", "path": rel, "ok": not bad, "text": text[:4000]})
        return text[:30000]

    def t_debug(self, path: str, line: int, expressions: list) -> str:
        rel, full = self.spath(path, must_exist=True)
        if self.web:
            raise ToolProblem("the debugger needs Argon on a computer; in the browser use simulate, or "
                              "run_tests with print() of the values you want to see")
        p = subprocess.Popen([sys.executable, "-m", "pulse", "debug", full, "--json", "-b", str(int(line))],
                             cwd=os.path.dirname(full), env=self.app.env(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, deadline = [], time.time() + 20

        def ev():
            if time.time() > deadline:
                raise ToolProblem("the program did not reach that line within 20 seconds")
            ln = p.stdout.readline()
            return json.loads(ln) if ln.strip() else None

        try:
            while True:
                e = ev()
                if e is None or e.get("event") == "exited":
                    return f"the program finished without reaching line {line} (is it a line with a statement that runs?)"
                if e.get("event") == "error":
                    return "error: " + json.dumps(e)[:2000]
                if e.get("event") == "ask":
                    return "the program asks the user a question (form/choose/confirm) before that line; debug it in Argon"
                if e.get("event") == "stopped":
                    out.append(f"paused at line {e['line']} in {e['frames'][0]['name'] if e.get('frames') else 'program'}")
                    for sc in e.get("scopes", []):
                        out.append(f"{sc['scope']}:")
                        out += [f"  {v['name']} = {v['value']}" for v in sc["variables"]]
                    for x in (expressions or [])[:20]:
                        p.stdin.write(json.dumps({"cmd": "evaluate", "expr": str(x)}) + "\n")
                        p.stdin.flush()
                        v = ev()
                        out.append(f"{x} = {v.get('value') if v else '?'}")
                    return "\n".join(out)
        finally:
            p.kill()
            p.wait()
            for s in (p.stdin, p.stdout, p.stderr):
                s.close()

    def t_format(self, path: str) -> str:
        from ..fmt import format_source, same_tokens
        rel, full = self.spath(path, must_exist=True)
        if not rel.endswith(".pulse"):
            raise ToolProblem("format works on .pulse files")
        src = _read(full) or ""
        new = format_source(src)
        if new == src:
            return f"{rel} is already tidy"
        if not same_tokens(src, new):
            raise ToolProblem("formatting would change the meaning, so it was not done")
        return self._store(rel, full, new)

    def t_read_docs(self, topic: str) -> str:
        docs = os.path.join(PULSE_ROOT, "docs")
        topic = (topic or "index").strip().strip("/").removesuffix(".md")
        if topic == "index":
            pages = []
            for d, _, files in os.walk(docs):
                for f in sorted(files):
                    if f.endswith(".md"):
                        pages.append(os.path.relpath(os.path.join(d, f), docs).removesuffix(".md").replace(os.sep, "/"))
            return "Documentation pages:\n" + "\n".join(sorted(pages))
        full = os.path.realpath(os.path.join(docs, topic + ".md"))
        if not full.startswith(os.path.realpath(docs) + os.sep) or not os.path.isfile(full):
            raise ToolProblem(f"no page called {topic}; use topic 'index' for the list")
        return (_read(full) or "")[:50000]

    def t_update_plan(self, steps: list) -> str:
        clean = []
        for s in steps or []:
            if isinstance(s, dict) and s.get("text"):
                clean.append({"text": str(s["text"])[:300], "status": s.get("status") if s.get("status") in ("todo", "doing", "done") else "todo"})
        self.plan = clean
        self.emit({"type": "plan", "steps": clean})
        return "plan shown to the user"

    def t_library_new(self, name: str, description: str) -> str:
        from .. import packages as P
        try:
            P._check_name(name)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        rel = f"libs/{name}"
        if os.path.exists(os.path.join(self.shadow, "libs", name)) or os.path.exists(os.path.join(self.app.root, "libs", name)):
            raise ToolProblem(f"{rel} already exists")
        tmp = tempfile.mkdtemp()
        try:
            folder = P.new_library(tmp, name, description)
            out = []
            for f in sorted(os.listdir(folder)):
                frel, ffull = self.spath(f"{rel}/{f}")
                out.append(self._store(frel, ffull, _read(os.path.join(folder, f)) or ""))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return f"created {rel}/ (version 0.1.0). Replace the starter function with the real code.\n" + "\n".join(out)

    def t_library_check(self, folder: str) -> str:
        from .. import packages as P
        rel, full = self.spath(folder, must_exist=True)
        problems = P.check_library(full, P.library_root(self.shadow))
        self.emit({"type": "artifact", "kind": "library_check", "path": rel, "ok": not problems,
                   "text": "\n".join(problems) or "ready: it compiles, only declares things, and its tests pass"})
        return "\n".join(problems).replace(self.shadow + os.sep, "") or f"{rel} is ready: it compiles, only declares things, and its tests pass"

    # actions the user approves
    def _ask(self, kind: str, title: str, detail: str, always_ask: bool = True) -> bool:
        if self.mode == "auto" and not always_ask:
            self.emit({"type": "note", "text": f"Auto mode: {title}"})
            return True
        if self.web:
            return self._ask_later(kind, title, detail)
        did = secrets.token_hex(4)
        d = {"event": threading.Event(), "approved": False}
        self.decisions[did] = d
        self.emit({"type": "action", "id": did, "kind": kind, "title": title, "detail": detail, "status": "waiting"})
        while not d["event"].wait(0.5):
            self._check_stop()
        self._check_stop()
        self.emit({"type": "action_done", "id": did, "approved": d["approved"]})
        return d["approved"]

    def _ask_later(self, kind: str, title: str, detail: str) -> bool:
        """The browser can't pause a tool to wait for the user. The first call asks and ends the
        model's turn; the answer comes back as a message, and the same call again uses it."""
        answer = self._answers.pop((kind, title), None)
        if answer is not None:
            return answer
        did = secrets.token_hex(4)
        self.decisions[did] = {"event": threading.Event(), "approved": False, "key": (kind, title)}
        self.emit({"type": "action", "id": did, "kind": kind, "title": title, "detail": detail, "status": "waiting"})
        raise ToolProblem(f"this needs the user's approval ({title}). They have been asked. Stop here and say "
                          "you are waiting for their answer; you will get it as a message")

    def decide(self, did: str, approve: bool) -> dict:
        d = self.decisions.get(did)
        if d is None or d["event"].is_set():
            return {"error": "that request has already been answered"}
        d["approved"] = bool(approve)
        d["event"].set()
        if self.web and "key" in d:
            self._answers[d["key"]] = bool(approve)
            self.emit({"type": "action_done", "id": did, "approved": bool(approve)})
            self.inbox.put(f"The user {'approved' if approve else 'said no to'}: {d['key'][1]}. "
                           + ("Make the same tool call again to do it." if approve else "Do not do it."))
            self.kick()
        return {"ok": True}

    def _pending_under(self, rel_folder: str) -> list:
        return [p for p, c in self.changes.items() if c["status"] == "pending" and (p == rel_folder or p.startswith(rel_folder + "/"))]

    def _folder_files(self, rel: str) -> list:
        """Pending changes in a library folder, which approving an install or publish also accepts."""
        pend = self._pending_under(rel)
        bad = [p for p in pend if self.changes[p]["checker"]["errors"]]
        if bad:
            raise ToolProblem(f"fix the Pulse errors in {', '.join(bad)} first")
        if not pend and not os.path.isdir(os.path.join(self.app.root, *rel.split("/"))) \
                and not os.path.isdir(os.path.join(self.shadow, *rel.split("/"))):
            raise ToolProblem(f"there is no folder {rel}")
        return pend

    def _accept_all(self, paths: list) -> None:
        for p in paths:
            r = self.accept(p)
            if r.get("error"):
                raise ToolProblem(f"could not accept {p}: {r['error']}")

    def t_library_install(self, spec: str) -> str:
        from .. import packages as P
        spec = (spec or "").strip()
        local, pend = None, []
        if "/" in spec or spec.startswith("."):
            rel, _ = self.spath(spec)
            pend = self._folder_files(rel)
            local = os.path.join(self.app.root, *rel.split("/"))
        also = f" Approving also accepts its files: {', '.join(pend)}." if pend else ""
        if not self._ask("install", f"Install library {spec}", "Adds it to pulse_modules/ and pulse.json. "
                         "You can uninstall it later." + also, always_ask=bool(pend) and self.mode != "auto"):
            return "the user said no"
        self._accept_all(pend)
        lines = []
        try:
            if not P.find_project(self.app.root):
                P.init_project(self.app.root)
            P.install(P.library_root(self.app.root), local or spec, out=lines.append)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        self._sync_from_project("pulse_modules")
        self._sync_from_project("pulse.json")
        return "\n".join(lines)

    def t_library_remove(self, name: str) -> str:
        from .. import packages as P
        if not self._ask("remove", f"Uninstall library {name}", "Removes it from pulse_modules/ and pulse.json.",
                         always_ask=False):
            return "the user said no"
        lines = []
        try:
            P.remove(P.library_root(self.app.root), name, out=lines.append)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        self._sync_from_project("pulse_modules")
        self._sync_from_project("pulse.json")
        return "\n".join(lines)

    def t_library_publish(self, folder: str) -> str:
        from .. import packages as P
        rel, full = self.spath(folder, must_exist=True)
        pend = self._folder_files(rel)
        real = os.path.join(self.app.root, *rel.split("/"))
        try:
            meta, _ = P._from_folder(full)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        reg = P.default_registry()
        also = f" Approving also accepts its files: {', '.join(pend)}." if pend else ""
        if not self._ask("publish", f"Publish {meta['name']} {meta['version']}",
                         f"Adds this version to the registry at {reg}. A published version never changes." + also):
            return "the user said no"
        self._accept_all(pend)
        lines = []
        try:
            P.publish(real, reg, out=lines.append)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        return "\n".join(lines)

    def t_library_retire(self, spec: str, reason: str, replacement: str = "") -> str:
        from .. import packages as P
        reg = P.default_registry()
        if not self._ask("retire", f"Retire {spec}", f"Reason: {reason}" + (f". Use instead: {replacement}" if replacement else "")
                         + f". New installs will skip it (registry: {reg})."):
            return "the user said no"
        lines = []
        try:
            P.retire(spec, reason, replacement or None, reg, out=lines.append)
        except P.PackageError as e:
            raise ToolProblem(str(e))
        return "\n".join(lines)

    def t_git_status(self) -> str:
        try:
            st = self.app.git_status()
        except Exception as e:
            raise ToolProblem(str(e))
        if not st.get("repo"):
            return "the project is not a Git repository"
        files = "\n".join(f"  {f['index']}{f['work']} {f['path']}" for f in st["files"]) or "  (no changes)"
        return f"branch {st['branch']} (ahead {st['ahead']}, behind {st['behind']})\n{files}"

    def t_git_commit(self, message: str) -> str:
        if self.web:
            raise ToolProblem("Git needs Argon on a computer; in the browser the project is saved in the browser")
        pend = [p for p, c in self.changes.items() if c["status"] == "pending"]
        note = f" ({len(pend)} change(s) still wait for review and are not included)" if pend else ""
        if not self._ask("commit", "Commit the accepted changes", f"Message: {message}{note}"):
            return "the user said no"
        try:
            st = self.app.git_status()
            if not st.get("repo"):
                raise ToolProblem("the project is not a Git repository")
            if st["files"]:
                self.app.git_stage([f["path"] for f in st["files"]])
            r = self.app.git_commit(message)
        except Exception as e:
            raise ToolProblem(str(e))
        return "committed " + r["committed"]

    def t_finish(self, summary: str) -> str:
        changes = [{"path": p, "kind": c["kind"], "status": c["status"], "errors": c["checker"]["errors"],
                    "warnings": c["checker"]["warnings"]} for p, c in sorted(self.changes.items())]
        self.emit({"type": "artifact", "kind": "walkthrough", "text": summary, "changes": changes})
        return "the user has your walkthrough"

    # ---- review: diffs, accept, reject -----------------------------------------------------
    def change_list(self) -> list:
        out = []
        for rel, c in sorted(self.changes.items()):
            if c.get("final"):                        # accepted or rejected: show what it was
                out.append(dict(c["final"], status=c["status"], conflict=False))
                continue
            proj = os.path.join(self.app.root, *rel.split("/"))
            old = _read(proj) if os.path.isfile(proj) else ""
            new = "" if c["kind"] == "delete" else (_read(os.path.join(self.shadow, *rel.split("/"))) or "")
            diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{rel}", f"b/{rel}", n=3))
            conflict = c["status"] == "pending" and old != (self.base.get(rel) or "") and old != new
            out.append({"path": rel, "kind": c["kind"], "status": c["status"], "checker": c["checker"],
                        "diff": diff[:200000], "conflict": conflict,
                        "added": sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")),
                        "removed": sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))})
        return out

    def _freeze(self, rel: str) -> None:
        """Keep the diff of a change as it was when the user decided on it."""
        snap = next((x for x in self.change_list() if x["path"] == rel), None)
        if snap:
            self.changes[rel]["final"] = {k: v for k, v in snap.items() if k not in ("status", "conflict")}

    def accept(self, rel: str, force: bool = False) -> dict:
        with self.lock:
            c = self.changes.get(rel)
            if c is None or c["status"] != "pending":
                return {"error": f"{rel} has no change waiting"}
            proj = os.path.join(self.app.root, *rel.split("/"))
            shadow = os.path.join(self.shadow, *rel.split("/"))
            current = _read(proj) if os.path.isfile(proj) else None
            if not force and (current or "") != (self.base.get(rel) or "") and current != _read(shadow):
                return {"error": f"{rel} was changed in the editor since the agent read it", "conflict": True}
            self._freeze(rel)
            if c["kind"] == "delete":
                if os.path.isfile(proj):
                    os.remove(proj)
                self.base[rel] = None
            else:
                text = _read(shadow) or ""
                os.makedirs(os.path.dirname(proj), exist_ok=True)
                with open(proj, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
                self.base[rel] = text
            c["status"] = "accepted"
        self.emit({"type": "change", "path": rel, "status": "accepted"})
        return {"ok": True, "path": rel}

    def reject(self, rel: str) -> dict:
        with self.lock:
            c = self.changes.get(rel)
            if c is None or c["status"] != "pending":
                return {"error": f"{rel} has no change waiting"}
            self._freeze(rel)
            proj = os.path.join(self.app.root, *rel.split("/"))
            shadow = os.path.join(self.shadow, *rel.split("/"))
            if os.path.isfile(proj):
                os.makedirs(os.path.dirname(shadow), exist_ok=True)
                shutil.copyfile(proj, shadow)
            elif os.path.isfile(shadow):
                os.remove(shadow)
            c["status"] = "rejected"
        self.emit({"type": "change", "path": rel, "status": "rejected"})
        msg = f"The user rejected your change to {rel}; it is back to the project's version."
        if self.busy:
            self.inbox.put(msg)                      # read between the agent's steps
        else:
            with self.lock:                          # told with the user's next message
                self._pending_note = getattr(self, "_pending_note", []) + [msg]
        return {"ok": True, "path": rel}

    def take_notes(self) -> str:
        notes = getattr(self, "_pending_note", [])
        self._pending_note = []
        return "\n".join(notes)


class ToolProblem(Exception):
    """A tool call the model can fix; the message goes back to it."""


# ---- the Argon side --------------------------------------------------------------------------
class AgentMixin:
    def agent_providers(self) -> dict:
        from ..llm import provider_info
        return {"providers": provider_info()}

    def agent_models(self, provider: str) -> dict:
        from ..llm import list_models
        return {"models": list_models(provider)}

    def _agents(self) -> dict:
        return self.__dict__.setdefault("_agent_sessions", {})

    def agent_start(self, provider: str, model: str, mode: str, task: str, budget=None) -> dict:
        from .ide import ApiProblem
        live = self._agents()
        if len(live) >= MAX_SESSIONS:
            raise ApiProblem(f"{MAX_SESSIONS} agents are open already; end one in the Agent Manager first")
        title = next((ln.strip() for ln in (task or "").splitlines() if ln.strip()), "New agent")
        title = title if len(title) <= 70 else title[:67] + "..."
        try:
            b = float(budget) if budget not in (None, "") else None
        except (TypeError, ValueError):
            raise ApiProblem("the spending limit must be a number of dollars, e.g. 1.50")
        try:
            s = AgentSession(self, provider, model or None, mode, title=title, budget=b)
        except LLMError as e:
            raise ApiProblem(str(e))
        self._agents()[s.id] = s
        s.emit({"type": "started", "label": s.label, "mode": s.mode})
        if task:
            s.send(task)
        return {"id": s.id, "label": s.label, "mode": s.mode, "spend": s.spend()}

    def agent(self, aid: str) -> AgentSession:
        from .ide import ApiProblem
        s = self._agents().get(aid)
        if s is None:
            raise ApiProblem("that agent session has ended")
        return s

    def agent_send(self, aid: str, text: str) -> dict:
        s = self.agent(aid)
        notes = s.take_notes()
        if notes and (text or "").strip():
            s.emit({"type": "user", "text": text.strip()})
            s.inbox.put(notes + "\n\n" + text.strip())
            s.kick()
        else:
            s.send(text)
        return {"ok": True}

    def agent_poll(self, aid: str, since: int) -> dict:
        s = self.agent(aid)
        deadline = time.time() + (0 if s.web else 0.8)      # the browser can't wait here: answers arrive between calls
        while True:
            evs, total = s.read(int(since))
            if evs or time.time() > deadline:
                return {"events": evs, "next": total, "busy": s.busy}
            time.sleep(0.05)

    def agent_list(self) -> dict:
        """Every open agent, newest first, and how many things wait for the user."""
        rows = sorted((s.summary() for s in self._agents().values()), key=lambda r: -r["created"])
        needs = sum(len(r["waiting"]) + (1 if r["pending"] and r["state"] != "working" else 0) for r in rows)
        overlaps = {}
        for r in rows:
            for f in r["files"]:
                overlaps.setdefault(f, []).append(r["id"])
        spent = [r["spend"]["cost"] for r in rows if r["spend"]["cost"] is not None]
        return {"agents": rows, "needs_you": needs, "max": MAX_SESSIONS, "spent": round(sum(spent), 4),
                "overlaps": {f: ids for f, ids in overlaps.items() if len(ids) > 1},
                "knowledge": next((k for k in KNOWLEDGE_FILES if os.path.isfile(os.path.join(self.root, k))), None)}

    def agent_knowledge(self) -> dict:
        """Create PULSE.md with a starter outline if the project has no knowledge file yet."""
        for k in KNOWLEDGE_FILES:
            if os.path.isfile(os.path.join(self.root, k)):
                return {"path": k, "created": False}
        path = os.path.join(self.root, KNOWLEDGE_FILES[0])
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(KNOWLEDGE_STARTER.format(name=os.path.basename(self.root)))
        return {"path": KNOWLEDGE_FILES[0], "created": True}

    def agent_changes(self, aid: str) -> dict:
        return {"changes": self.agent(aid).change_list()}

    def agent_review(self, aid: str, action: str, path: str, force: bool = False) -> dict:
        s = self.agent(aid)
        paths = [p for p, c in s.changes.items() if c["status"] == "pending"] if path == "*" else [path]
        results = []
        for p in sorted(paths):
            if action == "accept":
                if path == "*" and s.changes[p]["checker"]["errors"] and not force:
                    results.append({"path": p, "error": "has Pulse errors; accept it on its own if you are sure"})
                    continue
                results.append(dict(s.accept(p, force), path=p))
            else:
                results.append(dict(s.reject(p), path=p))
        return {"results": results, "changes": s.change_list()}

    def agent_decide(self, aid: str, did: str, approve: bool) -> dict:
        return self.agent(aid).decide(did, approve)

    def agent_budget(self, aid: str, budget) -> dict:
        from .ide import ApiProblem
        try:
            return self.agent(aid).set_budget(budget)
        except ToolProblem as e:
            raise ApiProblem(str(e))

    def agent_stop(self, aid: str) -> dict:
        self.agent(aid).stop()
        return {"ok": True}

    def agent_close(self, aid: str) -> dict:
        s = self._agents().pop(aid, None)
        if s:
            s.close()
        return {"ok": True}


KNOWLEDGE_STARTER = """# {name}: notes for the coding agents

Every Argon agent reads this file at the start of its work. Keep it short and true.

## About this project

- What it is for:
- Who uses it:

## Rules

- Units we use (for example mL/hours for infusions, mg/kg for doses):
- Guidelines to follow (for example WHO, NICE, our hospital formulary):
- Names: (for example snake_case functions, one library per clinical topic)
- Never:

## Decisions

- (dates and decisions the team has made)
"""
