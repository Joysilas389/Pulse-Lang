"""`pulse agent`: the Argon coding agent in the terminal (no browser needed).

    pulse agent "Write a paracetamol dose function with tests"
    pulse agent --provider openai --model gpt-5 --limit 2
    pulse agent                      # asks what to build

It is the same agent as in Argon: a private copy of the project, every change checked by Pulse,
approvals for installs and commits, and you accept or reject each changed file at the end of
each turn. The key comes from the environment (export ANTHROPIC_API_KEY=... and so on).
"""
from __future__ import annotations

import os
import shutil
import sys
import time

from ..llm import LLMError, PROVIDERS, provider_info

COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None and os.environ.get("TERM") != "dumb"


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def green(t): return _c("32", t)
def red(t): return _c("31", t)
def dim(t): return _c("2", t)
def bold(t): return _c("1", t)


def _ask(prompt: str, inp=input) -> str:
    try:
        return inp(prompt).strip()
    except EOFError:
        return ""


def _pick_provider(given: str | None) -> str | None:
    if given:
        return given
    ready = [p for p in provider_info() if p["ready"] and not p["local"]]
    if ready:
        return ready[0]["id"]
    print(red("No model service is set up.") + " Set a key in the terminal first, for example:\n"
          "  export ANTHROPIC_API_KEY=sk-ant-...\n"
          "or use a model on this device: pulse agent --provider ollama --model qwen2.5-coder")
    return None


def _money(spend: dict) -> str:
    cost = spend.get("cost")
    tokens = spend.get("tokens", 0)
    shown = f"{tokens / 1000:.1f}k tokens" if tokens >= 1000 else f"{tokens} tokens"
    if cost is None:
        return shown
    limit = f" of ${spend['budget']:.2f}" if spend.get("budget") else ""
    return f"${cost:.3f}{limit}, {shown}"


class TerminalAgent:
    def __init__(self, app, aid: str, out=print, inp=input):
        self.app, self.aid, self.out, self.inp = app, aid, out, inp
        self.since = 0

    def show(self, e: dict) -> None:
        t, out = e["type"], self.out
        if t == "assistant":
            out("\n" + e["text"])
        elif t == "tool":
            args = ", ".join(f"{k}={v}" for k, v in e.get("args", {}).items() if k in ("path", "name", "spec", "folder", "text", "topic", "mode"))
            out(dim(f"  · {e['name']}" + (f" {args}" if args else "")))
        elif t == "tool_done" and not e.get("ok"):
            out(red(f"    ✗ {e['summary'][:300]}"))
        elif t == "plan":
            marks = {"done": green("✓"), "doing": "✱", "todo": "○"}
            out(bold("\nPlan"))
            for st in e["steps"]:
                out(f"  {marks.get(st['status'], '○')} {st['text']}")
        elif t == "artifact" and e.get("kind") != "walkthrough":
            mark = green("✓") if e.get("ok") else red("✗")
            out(f"  {mark} {e['kind']}: {e.get('path', '')}")
            if not e.get("ok"):
                out(dim("    " + "\n    ".join(e.get("text", "").splitlines()[-12:])))
        elif t == "artifact":
            out(bold("\nWalkthrough") + "\n" + e.get("text", ""))
        elif t == "change" and e.get("status") == "pending":
            verdict = green("passes Pulse's checks") if not e.get("errors") else red(f"{e['errors']} error(s)")
            out(f"  {e.get('kind', 'change')} {e['path']}: {verdict}")
        elif t == "note":
            out(dim(e["text"]))
        elif t in ("error", "limit"):
            out(red(e["text"]))
        elif t == "action":
            yes = _ask(f"\n{bold('Approve?')} {e['title']}\n  {e.get('detail', '')[:400]}\n  [y/N] ", self.inp).lower()
            self.app.agent_decide(self.aid, e["id"], yes in ("y", "yes"))

    def run_turn(self) -> None:
        """Show events until the agent is idle again."""
        seen_working = False
        while True:
            r = self.app.agent_poll(self.aid, self.since)
            self.since = r["next"]
            for e in r["events"]:
                if e["type"] == "status":
                    seen_working = seen_working or e["state"] == "working"
                    if e["state"] == "idle" and seen_working:
                        self._drain()
                        return
                    continue
                self.show(e)
            if not r["events"]:
                time.sleep(0.1)

    def _drain(self) -> None:
        r = self.app.agent_poll(self.aid, self.since)
        self.since = r["next"]
        for e in r["events"]:
            if e["type"] != "status":
                self.show(e)

    def review(self) -> None:
        pending = [c for c in self.app.agent_changes(self.aid)["changes"] if c["status"] == "pending"]
        if not pending:
            return
        self.out(bold(f"\n{len(pending)} changed file(s) wait for you:"))
        for c in pending:
            v = green("passes") if not c["checker"]["errors"] else red(f"{c['checker']['errors']} error(s)")
            self.out(f"  {c['path']} ({c['kind']}, +{c['added']} -{c['removed']}) {v}")
        while True:
            a = _ask("Accept all that pass (a), go through each (e), see the diffs (d), leave them (Enter)? ",
                     self.inp).lower()
            if a == "d":
                for c in pending:
                    self.out(self._colour_diff(c["diff"]))
                continue
            break
        if a == "a":
            r = self.app.agent_review(self.aid, "accept", "*")
            for x in r["results"]:
                self.out((green("  accepted ") + x["path"]) if x.get("ok") else red(f"  {x['path']}: {x.get('error')}"))
        elif a == "e":
            for c in pending:
                self.out(self._colour_diff(c["diff"]))
                ans = _ask(f"{c['path']}: accept (y), reject (n), skip (Enter)? ", self.inp).lower()
                if ans in ("y", "yes"):
                    x = self.app.agent_review(self.aid, "accept", c["path"])["results"][0]
                    if x.get("error") and "editor" in x["error"]:
                        if _ask(red(x["error"]) + " Replace it anyway? [y/N] ", self.inp).lower() in ("y", "yes"):
                            x = self.app.agent_review(self.aid, "accept", c["path"], force=True)["results"][0]
                    self.out(green("  accepted") if x.get("ok") else red(f"  {x.get('error')}"))
                elif ans in ("n", "no"):
                    self.app.agent_review(self.aid, "reject", c["path"])
                    self.out("  rejected")

    @staticmethod
    def _colour_diff(diff: str) -> str:
        out = []
        for ln in diff.splitlines():
            if ln.startswith("+") and not ln.startswith("+++"):
                out.append(green(ln))
            elif ln.startswith("-") and not ln.startswith("---"):
                out.append(red(ln))
            else:
                out.append(dim(ln) if ln.startswith(("@@", "---", "+++")) else ln)
        return "\n".join(out)


def run(folder: str, task: str | None, provider: str | None, model: str | None, auto: bool,
        limit: float | None, inp=input, out=print) -> int:
    from .server import Argon
    from .ide import ApiProblem
    root = os.path.realpath(folder)
    if not os.path.isdir(root):
        out(red(f"pulse agent: {folder} is not a folder"))
        return 1
    pid = _pick_provider(provider)
    if pid is None:
        return 1
    if pid not in PROVIDERS and pid != "script":
        out(red(f"pulse agent: unknown model service '{pid}'. Choose one of: {', '.join(PROVIDERS)}"))
        return 1
    app = Argon(root)
    try:
        out(bold("Pulse coding agent") + dim(f"  ·  project {os.path.basename(root)}  ·  "
                                              f"{'applies changes that pass' if auto else 'you review every change'}"))
        if not task:
            task = _ask("What should it build? ", inp)
            if not task:
                return 0
        try:
            r = app.agent_start(pid, model or "", "auto" if auto else "review", task, limit)
        except ApiProblem as e:
            out(red(f"pulse agent: {e}"))
            return 1
        out(dim(f"{r['label']}. Ctrl+C stops it.\n"))
        ta = TerminalAgent(app, r["id"], out, inp)
        while True:
            try:
                ta.run_turn()
            except KeyboardInterrupt:
                app.agent_stop(r["id"])
                out(red("\nStopping..."))
                ta.run_turn()
            ta.review()
            out(dim(f"\nSpent so far: {_money(app.agent(r['id']).spend())}"))
            nxt = _ask("\nAnything else? (Enter to finish) > ", inp)
            if not nxt:
                break
            if nxt.lower().startswith("limit "):
                try:
                    app.agent_budget(r["id"], nxt.split()[1].lstrip("$"))
                    out(f"Spending limit is now ${float(nxt.split()[1].lstrip('$')):.2f}")
                except (ApiProblem, ValueError, IndexError) as e:
                    out(red(str(e)))
                nxt = "Continue where you stopped."
            app.agent_send(r["id"], nxt)
        left = [c for c in app.agent_changes(r["id"])["changes"] if c["status"] == "pending"]
        if left:
            out(dim(f"{len(left)} change(s) were not accepted and are thrown away."))
        return 0
    except LLMError as e:
        out(red(f"pulse agent: {e}"))
        return 1
    finally:
        for s in list(app._agents().values()):
            s.close()
        shutil.rmtree(app.bin, ignore_errors=True)
