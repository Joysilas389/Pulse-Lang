"""AI inside the editor, and the live preview of web apps.

  * Ask AI (Ctrl+K): select code (or put the cursor somewhere), say what to change. The model
    answers with new code for that part; Pulse checks the whole file with the change before you
    see it, and asks the model once more if the change brought new errors. You accept or reject
    the diff.
  * Suggestions as you type: after a short pause the model proposes the next few lines, shown in
    grey. Tab (or the Accept button) takes them. Off until you switch it on.
  * Preview: runs `pulse app` or `pulse serve` for the open file on a free port of this device.

Every model call is counted (tokens and, where the price is known, dollars) and shown to you.
Keys never leave the server (see pulse/llm.py).
"""
from __future__ import annotations

import difflib
import os
import re
import threading

from ..llm import LLMError, cost_of, plain_conversation, price_of
from .ide import ApiProblem

PULSE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
QUICK_MODELS = {"claude": "claude-haiku-5-5"}      # suggestions as you type: a fast, cheap model
MAX_SUGGESTION_LINES = 8


def _cheat() -> str:
    try:
        with open(os.path.join(PULSE_ROOT, "docs", "guide", "24-cheat-sheet.md"), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


EDIT_SYSTEM = """You change Pulse code inside Argon, the IDE for Pulse, a programming language for medicine.
Pulse checks units, patient-data privacy (confidential fields) and AI safety before anything runs.
You get a file with the part to change marked, and an instruction. Reply with the new code for the
marked part only, in one ```pulse code block, then nothing else. Keep the surrounding indentation.
If the marked part is empty, reply with the code to insert at that point. Medical content must be
accurate: if you encode a clinical rule, name its source in a /// comment.

"""

COMPLETE_SYSTEM = """You complete Pulse code as the user types in Argon, the IDE for Pulse (a programming
language for medicine). Reply with only the text that goes at <CURSOR>: no explanation, no code
fence, at most 8 lines, nothing if no completion is useful. Never repeat code that is already
before or after the cursor. Use correct units.

"""


def _code_block(text: str) -> str:
    m = re.search(r"```[a-zA-Z]*\n(.*?)```", text, re.S)
    return m.group(1) if m else text


class AssistMixin:
    # ---- spending of the editor's AI ---------------------------------------------------------
    def _ai(self) -> dict:
        return self.__dict__.setdefault("_ai_state", {
            "lock": threading.Lock(), "calls": 0, "tokens": 0, "cost": 0.0, "unknown": 0})

    def _ai_count(self, provider: str, model: str, usage: dict) -> None:
        st = self._ai()
        with st["lock"]:
            st["calls"] += 1
            st["tokens"] += sum(int(usage.get(k, 0) or 0) for k in ("input", "output", "cache_read", "cache_write"))
            c = cost_of(usage, price_of(provider, model))
            if c is None:
                st["unknown"] += 1
            else:
                st["cost"] += c

    def ai_usage(self) -> dict:
        st = self._ai()
        agents = [s.spend() for s in self._agents().values()] if hasattr(self, "_agents") else []
        return {"editor": {"calls": st["calls"], "tokens": st["tokens"], "cost": round(st["cost"], 4),
                           "unpriced_calls": st["unknown"]},
                "agents": {"tokens": sum(a["tokens"] for a in agents),
                           "cost": round(sum(a["cost"] or 0 for a in agents), 4)}}

    def _ai_conv(self, provider: str, model: str, system: str, quick: bool):
        if not provider:
            raise ApiProblem("choose a model service first")
        try:
            return plain_conversation(provider, model or None, system, quick)
        except LLMError as e:
            raise ApiProblem(str(e))

    def _ai_step(self, conv, provider: str, model: str):
        try:
            turn = conv.step()
        except LLMError as e:
            raise ApiProblem(str(e))
        self._ai_count(provider, model, turn.usage)
        if turn.stop == "refusal":
            raise ApiProblem("the model declined this request")
        return turn

    def _check_text(self, full: str, text: str) -> dict:
        from ..lang import Analysis, norm
        mine = norm(full)
        try:
            an = Analysis(text, full)
        except RecursionError:
            return {"errors": 1, "warnings": 0, "problems": [{"severity": "error", "line": 1, "col": 1,
                                                                "kind": "SyntaxError", "message": "nested too deeply"}]}
        probs = [{"severity": getattr(d, "severity", "error"), "line": d.line, "col": d.col, "kind": d.kind,
                  "message": d.message, "hint": d.hint} for d in an.diagnostics if not d.file or norm(d.file) == mine]
        errors = sum(p["severity"] == "error" for p in probs)
        return {"errors": errors, "warnings": len(probs) - errors, "problems": probs[:30]}

    # ---- Ask AI: change the selected code ----------------------------------------------------
    def ai_edit(self, path: str, text: str, start: int, end: int, instruction: str,
                provider: str, model: str = "") -> dict:
        instruction = (instruction or "").strip()
        if not instruction:
            raise ApiProblem("say what to change")
        if not isinstance(text, str) or len(text) > 400_000:
            raise ApiProblem("the file is too large for Ask AI")
        start, end = max(0, min(int(start), len(text))), max(0, min(int(end), len(text)))
        if end < start:
            start, end = end, start
        full = self.path(path or "untitled.pulse", must_exist=False)
        is_pulse = full.endswith(".pulse")
        before = self._check_text(full, text) if is_pulse else None
        marked = text[:start] + "<<<SELECTED>>>" + text[start:end] + "<<<END>>>" + text[end:]
        conv, used = self._ai_conv(provider, model, EDIT_SYSTEM + "# Pulse cheat sheet\n\n" + _cheat(), False)
        conv.add_user(f"File {self.rel(full)}:\n```pulse\n{marked}\n```\n\n"
                      f"The part to change is between <<<SELECTED>>> and <<<END>>>"
                      f"{' (empty: insert there)' if start == end else ''}.\n\nInstruction: {instruction}")
        turn = self._ai_step(conv, provider, used)
        repl = _code_block(turn.text)
        if text[start:end].endswith("\n") and not repl.endswith("\n"):
            repl += "\n"
        new = text[:start] + repl + text[end:]
        check = self._check_text(full, new) if is_pulse else None
        retried = False
        if is_pulse and check["errors"] > before["errors"]:
            retried = True
            conv.add_user("Pulse found errors in the file with your change:\n" + "\n".join(
                f"line {p['line']}:{p['col']} {p['kind']}: {p['message']}" + (f" ({p['hint']})" if p.get("hint") else "")
                for p in check["problems"] if p["severity"] == "error")
                + "\nReply again with corrected code for the marked part, in one ```pulse block.")
            turn = self._ai_step(conv, provider, used)
            repl2 = _code_block(turn.text)
            if text[start:end].endswith("\n") and not repl2.endswith("\n"):
                repl2 += "\n"
            new2 = text[:start] + repl2 + text[end:]
            check2 = self._check_text(full, new2)
            if check2["errors"] <= check["errors"]:
                repl, new, check = repl2, new2, check2
        diff = "".join(difflib.unified_diff(text.splitlines(True), new.splitlines(True),
                                            "before", "after", n=2))
        return {"replacement": repl, "start": start, "end": end, "text": new, "diff": diff, "check": check,
                "errors_before": before["errors"] if before else 0, "retried": retried, "model": used,
                "usage": self.ai_usage()}

    # ---- suggestions as you type -------------------------------------------------------------
    def ai_complete(self, path: str, text: str, offset: int, provider: str, model: str = "") -> dict:
        if not isinstance(text, str):
            raise ApiProblem("no text")
        offset = max(0, min(int(offset), len(text)))
        model = model or QUICK_MODELS.get(provider, "")
        full = self.path(path or "untitled.pulse", must_exist=False)
        conv, used = self._ai_conv(provider, model, COMPLETE_SYSTEM + "# Pulse cheat sheet\n\n" + _cheat(), True)
        before, after = text[max(0, offset - 4000):offset], text[offset:offset + 1500]
        conv.add_user(f"File {self.rel(full)}:\n{before}<CURSOR>{after}")
        turn = self._ai_step(conv, provider, used)
        s = turn.text
        if "```" in s:
            s = _code_block(s)
        s = s.replace("<CURSOR>", "")
        line_start = before[before.rfind("\n") + 1:]
        if line_start and s.startswith(line_start):          # the model repeated the start of the line
            s = s[len(line_start):]
        lines = s.split("\n")[:MAX_SUGGESTION_LINES]
        s = "\n".join(lines).rstrip()
        if s.strip() and after.lstrip().startswith(s.strip()):
            s = ""
        return {"suggestion": s[:800], "model": used, "usage": self.ai_usage()}

    # ---- live preview ------------------------------------------------------------------------
    def preview_start(self, path: str, mode: str) -> dict:
        from .preview import Preview, PreviewError
        full = self.path(path)
        self.preview_stop()
        try:
            self._preview = Preview(self.root, self.rel(full), mode, self.env())
        except PreviewError as e:
            raise ApiProblem(f"the preview did not start: {e}")
        return self.preview_status()

    def preview_stop(self) -> dict:
        pv = self.__dict__.get("_preview")
        if pv is not None:
            pv.stop()
            self._preview = None
        return {"running": False}

    def preview_status(self) -> dict:
        pv = self.__dict__.get("_preview")
        if pv is None:
            return {"running": False}
        return {"running": pv.alive(), "url": pv.url, "mode": pv.mode, "path": pv.rel, "port": pv.port,
                "output": pv.output()[-4000:]}

    def _live_preview(self):
        pv = self.__dict__.get("_preview")
        if pv is None or not pv.alive():
            raise ApiProblem("no preview is running: press Preview first")
        return pv

    def preview_list(self) -> dict:
        from .preview import PreviewError
        try:
            return {"functions": self._live_preview().api_list()}
        except PreviewError as e:
            raise ApiProblem(str(e))

    def preview_call(self, function: str, args: dict, user: str = "", pin: str = "") -> dict:
        import json
        from .preview import PreviewError
        if not isinstance(args, dict):
            raise ApiProblem("args must be an object")
        try:
            code, text = self._live_preview().call(function, args, user, pin)
        except PreviewError as e:
            raise ApiProblem(str(e))
        try:
            reply = json.loads(text)
        except ValueError:
            reply = text
        return {"status": code, "reply": reply}
