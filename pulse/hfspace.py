"""MedGemma (or another chat model) on a Hugging Face Space, as the model behind `consult(...)`.

No GPU is needed on your side: the Space runs the model on Hugging Face's shared ZeroGPU
hardware, and Pulse only sends it a question over HTTPS and reads the answer.

    export PULSE_MODEL_PROVIDER=medgemma          # use this instead of Claude
    export HF_TOKEN=hf_...                        # optional, but gives you your own daily GPU quota
    export PULSE_HF_SPACE=pedrottic/medgemma-2    # the default Space
    export PULSE_MEDGEMMA_MODEL=4b                # 4b (faster, default) or 26b (more accurate)

The Space exposes one Gradio endpoint, `chat`, that streams `{"reasoning", "content"}` updates.
Pulse calls it through Gradio's plain HTTP API (no `gradio_client` install, so it works on Termux):

    POST {space}/gradio_api/call/chat   {"data": [...]}   ->  {"event_id": "..."}
    GET  {space}/gradio_api/call/chat/{event_id}          ->  server-sent events, the last is the answer

MedGemma does not do tool calling or guaranteed JSON, so Pulse asks for a JSON object, pulls it
out of the reply, and gives the model one more try if the reply can't be read. Everything after
that is the same as with Claude: the answer is type-checked, then goes through the agent's
constraints and a clinician's sign-off. The verifier has already made sure no confidential field
is in the prompt, so nothing identifying leaves the device.
"""
from __future__ import annotations

import json
import os
import re

from .model import SYSTEM_PROMPT, Expect, ModelError

DEFAULT_SPACE = "pedrottic/medgemma-2"
DEFAULT_SPACE_MODEL = "4b"
ENDPOINT = "chat"
# ZeroGPU may need to start the GPU and load the model first, which can take a minute or two
DEFAULT_SPACE_TIMEOUT = 240.0

JSON_RULES = """Reply with ONLY a JSON object, no other text and no code fence. It must match \
this JSON schema:
{schema}"""


def space_url(space: str) -> str:
    """'owner/name' -> https://owner-name.hf.space ; a full address is kept as it is."""
    space = space.strip().rstrip("/")
    if space.startswith("https://huggingface.co/spaces/"):
        space = space[len("https://huggingface.co/spaces/"):]
    if space.startswith(("http://", "https://")):
        if space.startswith("http://") and not space.startswith(("http://127.0.0.1", "http://localhost")):
            raise ModelError("a Space on the internet must use https://")
        return space
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", space):
        raise ModelError(f"PULSE_HF_SPACE should look like owner/name, not {space!r}")
    sub = space.replace("/", "-").replace("_", "-").replace(".", "-").lower()
    return f"https://{sub}.hf.space"


def extract_json(text: str) -> dict:
    """The JSON object in a chat model's reply (it may add a code fence or a sentence around it)."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    texts = [fence.group(1)] if fence else []
    texts.append(text)
    dec = json.JSONDecoder()
    for t in texts:
        start = t.find("{")
        while start != -1:                       # the first '{' that starts a usable object
            try:
                data, _ = dec.raw_decode(t, start)
            except ValueError:
                data = None
            if isinstance(data, dict) and "value" in data:
                return data
            start = t.find("{", start + 1)
    raise ModelError("the model's answer was not valid JSON")


def read_events(text: str) -> tuple:
    """(final content, error or None) from Gradio's server-sent events."""
    content, error = "", None
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            raw = line[5:].strip()
            try:
                data = json.loads(raw) if raw else None
            except ValueError:
                data = raw
            if event == "error":
                error = _error_text(data)
            elif event in ("generating", "complete") and isinstance(data, list) and data:
                out = data[0]
                piece = out.get("content") if isinstance(out, dict) else out
                if isinstance(piece, str) and piece:
                    # updates are usually the whole answer so far; if a Space streams pieces, join them
                    if piece.startswith(content):
                        content = piece
                    elif not (event == "complete" and content.endswith(piece)):
                        content += piece
    return content, error


def _error_text(data) -> str:
    if isinstance(data, dict):
        data = data.get("error") or data.get("message") or data.get("detail")
    msg = str(data or "").strip()
    low = msg.lower()
    if "quota" in low:
        return ("the Space's free GPU time is used up for today (" + msg[:200] + "). Set HF_TOKEN to use your "
                "own Hugging Face quota, or wait for it to reset")
    return "the Space reported an error" + (f": {msg[:300]}" if msg else
                                             " (no detail: it may be starting up, try again in a minute)")


class HFSpaceProvider:
    """consult() answered by a chat model on a Hugging Face Space (MedGemma by default)."""

    def __init__(self, space: str | None = None, model: str | None = None, token: str | None = None):
        self.space = space or os.environ.get("PULSE_HF_SPACE") or DEFAULT_SPACE
        self.base = space_url(self.space)
        self.model = model or os.environ.get("PULSE_MEDGEMMA_MODEL") or DEFAULT_SPACE_MODEL
        self._token = token if token is not None else (os.environ.get("HF_TOKEN") or
                                                       os.environ.get("HUGGING_FACE_HUB_TOKEN"))
        self._params = None
        try:
            self.timeout = float(os.environ.get("PULSE_MODEL_TIMEOUT") or DEFAULT_SPACE_TIMEOUT)
        except ValueError:
            self.timeout = DEFAULT_SPACE_TIMEOUT
        if self.timeout <= 0:               # as model_timeout(): a nonsense value means the default
            self.timeout = DEFAULT_SPACE_TIMEOUT

    def name(self) -> str:
        return f"medgemma-{self.model}@{self.space}" if "medgemma" in self.space.lower() else f"{self.model}@{self.space}"

    # ---- HTTP --------------------------------------------------------------------------
    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "User-Agent": "pulse-lang"}
        if self._token:
            h["Authorization"] = "Bearer " + self._token
        return h

    def _call(self, url: str, body: dict | None, method: str, timeout: float) -> tuple:
        from .llm import LLMError, _request     # one HTTP helper for the terminal and the browser
        try:
            return _request(url, json.dumps(body).encode("utf-8") if body is not None else None,
                            self._headers(), timeout, method)
        except LLMError as e:
            raise ModelError(str(e).replace("the model service", "the Space"))

    def _check(self, status: int, text: str) -> None:
        if status in (401, 403):
            raise ModelError(f"the Space refused the request (HTTP {status}). Check HF_TOKEN, or that the Space is public")
        if status == 404:
            raise ModelError(f"no '{ENDPOINT}' endpoint at {self.base} (HTTP 404): is PULSE_HF_SPACE right, "
                             "and is the Space running?")
        if status == 429:
            raise ModelError("the Space is rate limiting requests; wait a moment and try again")
        if status in (502, 503):
            raise ModelError("the Space is asleep or starting up (HTTP %d); open it in a browser to wake it, "
                             "then try again" % status)
        if status >= 400:
            raise ModelError(f"the Space answered HTTP {status}: {text[:200]}")

    def parameters(self) -> list:
        """[(name, has_default, default)] of the endpoint, from the Space's /gradio_api/info."""
        if self._params is None:
            status, text = self._call(self.base + "/gradio_api/info", None, "GET", 30)
            self._check(status, text)
            try:
                ep = json.loads(text)["named_endpoints"]["/" + ENDPOINT]
                self._params = [(p["parameter_name"], p.get("parameter_has_default", False),
                                 p.get("parameter_default")) for p in ep["parameters"]]
            except (ValueError, KeyError, TypeError):
                raise ModelError(f"the Space at {self.base} has no '{ENDPOINT}' endpoint Pulse can use")
        return self._params

    def chat(self, text: str, system: str) -> str:
        """One question to the Space; the model's final reply text."""
        want = {"text": text, "files": [], "history": [], "model": self.model, "thinking": False,
                "system_prompt": system, "temperature": 0.2, "max_new_tokens": 1024}
        data = []
        for name, has_default, default in self.parameters():
            if name in want:
                data.append(want[name])
            elif has_default:
                data.append(default)
            else:
                raise ModelError(f"the Space's '{ENDPOINT}' endpoint needs '{name}', which Pulse doesn't know")
        status, body = self._call(f"{self.base}/gradio_api/call/{ENDPOINT}", {"data": data}, "POST", 60)
        self._check(status, body)
        try:
            event_id = json.loads(body)["event_id"]
        except (ValueError, KeyError, TypeError):
            raise ModelError("the Space did not accept the question")
        status, events = self._call(f"{self.base}/gradio_api/call/{ENDPOINT}/{event_id}", None, "GET", self.timeout)
        self._check(status, events)
        content, error = read_events(events)
        if error:
            raise ModelError(error)
        if not content.strip():
            raise ModelError("the Space returned an empty answer")
        return content

    # ---- the consult() interface -------------------------------------------------------
    def ask(self, prompt: str, expect: Expect, tools: list | None = None) -> dict:
        if tools:
            raise ModelError("consult(..., uses: ...) lets the model call Pulse actions, which MedGemma on a "
                             "Space can't do. Call the action yourself and put its result in the prompt, or use Claude")
        system = SYSTEM_PROMPT + "\n\n" + JSON_RULES.format(schema=json.dumps(expect.schema()))
        question = f"{prompt}\n\nAnswer with {expect.describe()}, as the JSON object described above."
        reply = self.chat(question, system)
        try:
            return extract_json(reply)
        except ModelError:
            # one more try, showing the model what went wrong
            again = (f"{question}\n\nYour previous reply could not be read as the required JSON object:\n"
                     f"{reply[:1500]}\n\nReply again with ONLY the JSON object.")
            return extract_json(self.chat(again, system))
