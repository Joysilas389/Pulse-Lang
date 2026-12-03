"""Chat models with tool calling, for the Argon coding agent.

One small interface over three kinds of service:

  * Claude, through the official Anthropic SDK (`pip install anthropic`), key ANTHROPIC_API_KEY;
  * any OpenAI-compatible service (OpenAI, Gemini, OpenRouter, Groq, DeepSeek, Mistral,
    Together, or your own address), through plain HTTPS;
  * models on this device (Ollama, LM Studio), which need no key.

API keys are read from the environment only. They are never sent to the browser, written to a
file, or included in an error message: Argon only tells the page *whether* a key is set.

Argon in the browser (web/, Pyodide) has no sockets and no SDK: there the same classes talk HTTPS
through the browser (`IN_BROWSER`), and the key is one the user typed into that browser, which
keeps it on the device and sends it only to the model service itself. Claude also works without
the SDK on a computer, through the same plain-HTTPS conversation (`ClaudeHTTPConversation`).

    conv = make_provider("claude", "claude-opus-5-5").conversation(system, tools)
    conv.add_user("Write a dosing library")
    turn = conv.step()            # Turn(text, calls=[ToolCall(id, name, args)], stop)
    conv.add_results([(call.id, "result text", False)])
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
IN_BROWSER = sys.platform == "emscripten"     # Argon in the browser (Pyodide)


class LLMError(Exception):
    """A model call failed; the message is safe to show (it never contains a key)."""


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str
    calls: list = field(default_factory=list)
    stop: str = "end"            # end | tools | length | refusal
    usage: dict = field(default_factory=dict)   # input, output, cache_read, cache_write (tokens)


@dataclass
class Tool:
    name: str
    description: str
    params: dict                 # JSON schema of the arguments (an object)


# ---- the services Argon knows -----------------------------------------------------------
PROVIDERS = {
    "claude": {"label": "Claude (Anthropic)", "kind": "claude", "key": "ANTHROPIC_API_KEY",
               "models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
               "default": DEFAULT_CLAUDE_MODEL},
    "openai": {"label": "OpenAI", "kind": "openai", "key": "OPENAI_API_KEY",
               "base": "https://api.openai.com/v1"},
    "gemini": {"label": "Google Gemini", "kind": "openai", "key": "GEMINI_API_KEY",
               "base": "https://generativelanguage.googleapis.com/v1beta/openai"},
    "openrouter": {"label": "OpenRouter (many models)", "kind": "openai", "key": "OPENROUTER_API_KEY",
                   "base": "https://openrouter.ai/api/v1"},
    "groq": {"label": "Groq", "kind": "openai", "key": "GROQ_API_KEY", "base": "https://api.groq.com/openai/v1"},
    "deepseek": {"label": "DeepSeek", "kind": "openai", "key": "DEEPSEEK_API_KEY", "base": "https://api.deepseek.com/v1"},
    "mistral": {"label": "Mistral", "kind": "openai", "key": "MISTRAL_API_KEY", "base": "https://api.mistral.ai/v1"},
    "together": {"label": "Together AI", "kind": "openai", "key": "TOGETHER_API_KEY", "base": "https://api.together.xyz/v1"},
    "ollama": {"label": "Ollama (on this device)", "kind": "openai", "key": None,
               "base": "http://127.0.0.1:11434/v1", "base_env": "OLLAMA_HOST"},
    "lmstudio": {"label": "LM Studio (on this device)", "kind": "openai", "key": None,
                 "base": "http://127.0.0.1:1234/v1"},
    "custom": {"label": "Other OpenAI-compatible service", "kind": "openai", "key": "PULSE_AGENT_API_KEY",
               "base_env": "PULSE_AGENT_BASE_URL", "key_optional": True},
}


# ---- what a model costs ----------------------------------------------------------------------
# US dollars per million tokens: (input, output, cache read, cache write). Anthropic's list prices;
# other services vary, so set PULSE_AGENT_PRICE="input,output" (dollars per million) to count them.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
}
# Claude models that accept the server-side fallback beta (a declined request is retried on another model)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5"}


def price_of(provider: str, model: str):
    """(input, output, cache_read, cache_write) dollars per million tokens, or None if unknown."""
    if provider in ("ollama", "lmstudio", "script"):
        return (0.0, 0.0, 0.0, 0.0)
    if model in PRICES:
        return PRICES[model]
    raw = os.environ.get("PULSE_AGENT_PRICE", "")
    try:
        i, o = (float(x) for x in raw.split(",")[:2])
        return (i, o, i, i)
    except ValueError:
        return None


def cost_of(usage: dict, price) -> float | None:
    if price is None:
        return None
    return (usage.get("input", 0) * price[0] + usage.get("output", 0) * price[1]
            + usage.get("cache_read", 0) * price[2] + usage.get("cache_write", 0) * price[3]) / 1_000_000


def plain_conversation(provider: str, model: str | None, system: str, quick: bool = False):
    """(conversation without tools, model name): for the editor's AI edits and suggestions."""
    prov = make_provider(provider, model)
    if isinstance(prov, ClaudeProvider):
        conv = prov.conversation(system, [], effort="low" if quick else "medium", max_tokens=2048 if quick else 16000)
    else:
        conv = prov.conversation(system, [])
    return conv, getattr(prov, "model", "") or (model or "")


def provider_info() -> list:
    """What the page may know: names, whether a key is set (never the key), default models."""
    out = []
    for pid, p in PROVIDERS.items():
        key = p.get("key")
        has_key = bool(key and os.environ.get(key)) or (pid == "claude" and bool(os.environ.get("ANTHROPIC_AUTH_TOKEN")))
        base = _base_url(pid)
        ready = (has_key or key is None or p.get("key_optional", False)) and bool(base or p["kind"] == "claude")
        out.append({"id": pid, "label": p["label"], "key_env": key, "has_key": has_key, "ready": ready,
                    "local": key is None, "models": p.get("models", []), "default": p.get("default", ""),
                    "needs_base": "base_env" in p and not p.get("base"), "base_set": bool(base)})
    return out


def _base_url(pid: str) -> str | None:
    p = PROVIDERS[pid]
    env = p.get("base_env")
    base = (os.environ.get(env) if env else None) or p.get("base")
    if base and pid == "ollama" and not base.rstrip("/").endswith("/v1"):
        base = base.rstrip("/")
        if not base.startswith(("http://", "https://")):
            base = "http://" + base
        base += "/v1"
    return base


def make_provider(pid: str, model: str | None = None):
    if pid == "script":            # tests and demos: only a script named in the environment
        if not os.environ.get("PULSE_AGENT_SCRIPT"):
            raise LLMError("set PULSE_AGENT_SCRIPT to a JSON file of scripted answers")
        return ScriptedProvider(os.environ["PULSE_AGENT_SCRIPT"])
    if pid not in PROVIDERS:
        raise LLMError(f"unknown model service '{pid}'")
    p = PROVIDERS[pid]
    if p["kind"] == "claude":
        return ClaudeProvider(model or p["default"])
    base = _base_url(pid)
    if not base:
        raise LLMError(f"set {p['base_env']} to the service's address (for example https://example.com/v1) "
                       "in the terminal before starting Argon")
    key = os.environ.get(p["key"]) if p.get("key") else None
    if p.get("key") and not key and not p.get("key_optional"):
        if IN_BROWSER:
            raise LLMError(f"{p['label']} needs an API key: press Set key to add yours. It stays in this "
                           "browser and is sent only to that service.")
        raise LLMError(f"{p['label']} needs an API key: in the terminal run  export {p['key']}=...  "
                       "then start Argon again. Argon never asks for the key itself.")
    if not model:
        raise LLMError(f"choose a model for {p['label']}")
    return OpenAIProvider(base, key, model, p["label"])


def list_models(pid: str) -> list:
    """Model names the service offers (best effort; [] if it can't say)."""
    p = PROVIDERS.get(pid)
    if p is None:
        return []
    if p["kind"] == "claude":
        return list(p["models"])
    base = _base_url(pid)
    if not base:
        return []
    key = os.environ.get(p["key"]) if p.get("key") else None
    if p.get("key") and not key and not p.get("key_optional"):
        return []
    try:
        data = _http_json(base.rstrip("/") + "/models", None, key, timeout=8, method="GET")
    except LLMError:
        return []
    names = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
    return sorted(set(names))[:300]


def _request(url: str, data: bytes | None, headers: dict, timeout: int, method: str) -> tuple:
    """(HTTP status, body text). Raises LLMError when the service can't be reached at all."""
    if IN_BROWSER:
        return _browser_request(url, data, headers, timeout, method)
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise LLMError(f"could not reach {_host(url)}: {getattr(e, 'reason', e)}. "
                       "If it runs on this device, is it started?")
    except (TimeoutError, OSError) as e:
        raise LLMError(f"the model service did not answer in time ({e})")


def _browser_request(url: str, data: bytes | None, headers: dict, timeout: int, method: str) -> tuple:
    """A blocking request from Pyodide. Argon runs Pulse in a Web Worker, where this is allowed
    and the page stays responsive."""
    import js  # noqa: PLC0415  (only exists inside Pyodide)
    xhr = js.XMLHttpRequest.new()
    xhr.open(method, url, False)
    for k, v in headers.items():
        if k.lower() != "user-agent":                    # browsers set this themselves
            xhr.setRequestHeader(k, v)
    try:
        xhr.send(data.decode("utf-8") if data is not None else None)
    except Exception:  # noqa: BLE001  (a JS network error: CORS, offline, blocked)
        raise LLMError(_browser_unreachable(url))
    if not xhr.status:
        raise LLMError(_browser_unreachable(url))
    return int(xhr.status), str(xhr.responseText or "")


def _browser_unreachable(url: str) -> str:
    if url.startswith("http://"):
        return (f"this page cannot reach {_host(url)}: a page on https:// may not call a service on this device "
                "over http://. Use a model service on the internet, or Argon on your computer")
    return (f"could not reach {_host(url)} from this browser. Check your connection; some services do not "
            "allow calls straight from a web page")


def browser_fetch(url: str, headers: dict, data: bytes | None, method: str, done) -> None:
    """Start a request without waiting (the agent in the browser): done(status, text) is called
    later; status 0 means it could not be sent, and text says why."""
    import js  # noqa: PLC0415
    from pyodide.ffi import create_once_callable  # noqa: PLC0415
    h = json.dumps({k: v for k, v in headers.items() if k.lower() != "user-agent"})
    js.pulseFetch(url, method, h, data.decode("utf-8") if data is not None else None,
                  create_once_callable(lambda status, text: done(int(status), str(text))))


def _host(url: str) -> str:
    return url.split("/v1")[0]


def _error_message(status: int, text: str, key_hint: str = "the key") -> str:
    try:
        detail = json.loads(text)
        err = detail.get("error")
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        msg = None
    if status in (401, 403):
        return f"the service refused the API key (HTTP {status}). Check {key_hint}"
    if status == 404:
        return f"not found (HTTP 404): check the model name. {msg or ''}".strip()
    if status == 429:
        return "rate limited by the service; wait a moment and try again"
    if status == 529:
        return "the service is overloaded right now; try again in a minute"
    return f"the service answered HTTP {status}: {str(msg or '')[:300]}"


def _http_json(url: str, body: dict | None, key: str | None, timeout: int = 300, method: str = "POST",
               headers: dict | None = None) -> dict:
    if url.startswith("http://") and not url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
        raise LLMError("a model service on the internet must use https://")
    h = {"Content-Type": "application/json", "User-Agent": "pulse-argon"}
    if key:
        h["Authorization"] = "Bearer " + key
    h.update(headers or {})
    data = json.dumps(body).encode("utf-8") if body is not None else None
    status, text = _request(url, data, h, timeout, method)
    return _read_json(status, text)


def _read_json(status: int, text: str, key_hint: str = "the key you exported") -> dict:
    if status >= 400:
        raise LLMError(_error_message(status, text, key_hint))
    try:
        return json.loads(text)
    except ValueError:
        raise LLMError("the service sent something that is not JSON")


# ---- Claude ---------------------------------------------------------------------------------
class ClaudeProvider:
    """Claude through the official SDK, as Pulse's consult() does."""

    def __init__(self, model: str):
        self.model = model
        self.label = "Claude " + model

    def conversation(self, system: str, tools: list, effort: str = "high", max_tokens: int = 16000):
        # the key first: it is the more common thing to be missing, and needs no install to check
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            if IN_BROWSER:
                raise LLMError("Claude needs an API key: press Set key to add yours. It stays in this browser "
                               "and is sent only to Anthropic.")
            raise LLMError("Claude needs an API key: in the terminal run  export ANTHROPIC_API_KEY=...  "
                           "then start Argon again. Argon never asks for the key itself.")
        try:
            if IN_BROWSER:
                raise ImportError("no SDK in the browser")
            import anthropic
        except ImportError:          # plain HTTPS works just as well: no install needed
            return ClaudeHTTPConversation(self.model, system, tools, effort, max_tokens)
        try:
            client = anthropic.Anthropic()
        except anthropic.AnthropicError as e:
            raise LLMError(f"could not start the Anthropic client: {type(e).__name__}")
        return ClaudeConversation(client, self.model, system, tools, effort, max_tokens)


class _NoSDKError(Exception):
    """Never raised: stands in for the SDK's error classes when the SDK isn't installed."""


class _NoSDK:
    AuthenticationError = PermissionDeniedError = NotFoundError = RateLimitError = _NoSDKError
    BadRequestError = APIStatusError = APIConnectionError = _NoSDKError


class ClaudeConversation:
    def __init__(self, client, model: str, system: str, tools: list, effort: str = "high", max_tokens: int = 16000):
        self.client, self.model = client, model
        self.effort, self.max_tokens = effort, max_tokens
        # the system prompt and tools never change during a session, so they are cached
        self.system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.params} for t in tools]
        self.messages: list = []

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def add_results(self, results: list) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": cid, "content": text, "is_error": bool(err)}
            for cid, text, err in results]})

    def step(self) -> Turn:
        try:
            import anthropic
        except ImportError:          # a client was handed in directly (as in tests): no SDK errors to map
            anthropic = _NoSDK
        try:
            extra = {}
            if self.model in FALLBACK_MODELS:
                # if a safety classifier declines, retry on a fallback model
                extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
            if self.tools:
                extra["tools"] = self.tools
            r = self.client.beta.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                system=self.system, messages=self.messages,
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
                **extra,
            )
        except anthropic.AuthenticationError:
            raise LLMError("the API key was rejected. Check ANTHROPIC_API_KEY")
        except anthropic.PermissionDeniedError:
            raise LLMError(f"this API key cannot use {self.model}")
        except anthropic.NotFoundError:
            raise LLMError(f"model '{self.model}' was not found")
        except anthropic.RateLimitError:
            raise LLMError("rate limited by the API; wait a moment and try again")
        except anthropic.BadRequestError as e:
            raise LLMError(f"the API rejected the request: {getattr(e, 'message', e)}")
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}")
        except anthropic.APIConnectionError:
            raise LLMError("could not reach the Anthropic API. Check your internet connection")
        # keep the whole reply (thinking blocks included) exactly as it came back
        self.messages.append({"role": "assistant", "content": r.content})
        text = "\n".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
        calls = [ToolCall(b.id, b.name, dict(b.input or {})) for b in r.content if getattr(b, "type", "") == "tool_use"]
        stop = {"tool_use": "tools", "max_tokens": "length", "refusal": "refusal"}.get(r.stop_reason, "end")
        u = getattr(r, "usage", None)
        usage = {"input": getattr(u, "input_tokens", 0) or 0, "output": getattr(u, "output_tokens", 0) or 0,
                 "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                 "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0} if u is not None else {}
        return Turn(text, calls, stop, usage)


class ClaudeHTTPConversation:
    """The Claude Messages API over plain HTTPS: for the browser, and computers without the SDK.
    It sends what ClaudeConversation sends through the SDK. `request()` and `take()` split one
    step in two, so the agent in the browser can wait for the answer without blocking."""

    def __init__(self, model: str, system: str, tools: list, effort: str = "high", max_tokens: int = 16000):
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.params} for t in tools]
        self.messages: list = []

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def add_results(self, results: list) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": cid, "content": text, "is_error": bool(err)}
            for cid, text, err in results]})

    def request(self) -> tuple:
        """(url, headers, body bytes) of the next model call. Reads the key; never stores it."""
        key = os.environ.get("ANTHROPIC_API_KEY")
        token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
        if not (key or token):
            raise LLMError("Claude needs an API key" + (": press Set key to add yours" if IN_BROWSER else
                           ": in the terminal run  export ANTHROPIC_API_KEY=..."))
        headers = {"Content-Type": "application/json", "anthropic-version": ANTHROPIC_VERSION,
                   "User-Agent": "pulse-argon"}
        if key:
            headers["x-api-key"] = key
        else:
            headers["Authorization"] = "Bearer " + token
        if IN_BROWSER:      # Anthropic answers a web page only when it says so: the key is the user's own
            headers["anthropic-dangerous-direct-browser-access"] = "true"
        body = {"model": self.model, "max_tokens": self.max_tokens, "system": self.system,
                "messages": self.messages, "output_config": {"effort": self.effort},
                "cache_control": {"type": "ephemeral"}}
        if self.model in FALLBACK_MODELS:
            headers["anthropic-beta"] = FALLBACK_BETA       # if a safety classifier declines, retry on a fallback model
            body["fallbacks"] = "default"
        if self.tools:
            body["tools"] = self.tools
        base = os.environ.get("ANTHROPIC_BASE_URL", "").rstrip("/")
        return (base + "/v1/messages" if base else ANTHROPIC_URL), headers, json.dumps(body).encode("utf-8")

    def take(self, status: int, text: str) -> Turn:
        """Read the answer to request(), add it to the conversation, and return the turn."""
        if status == 400:
            try:
                msg = json.loads(text)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                msg = text[:300]
            raise LLMError(f"the API rejected the request: {msg}")
        if status in (401, 403):
            raise LLMError("the API key was rejected. Check " + ("the key you set in this browser" if IN_BROWSER
                                                                 else "ANTHROPIC_API_KEY"))
        r = _read_json(status, text)
        content = r.get("content") or []
        # keep the whole reply (thinking blocks included) exactly as it came back
        self.messages.append({"role": "assistant", "content": content})
        out = "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
        calls = [ToolCall(b.get("id", ""), b.get("name", ""), dict(b.get("input") or {}))
                 for b in content if b.get("type") == "tool_use"]
        stop = {"tool_use": "tools", "max_tokens": "length", "refusal": "refusal"}.get(r.get("stop_reason"), "end")
        u = r.get("usage") or {}
        usage = {"input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0,
                 "cache_read": u.get("cache_read_input_tokens") or 0,
                 "cache_write": u.get("cache_creation_input_tokens") or 0} if u else {}
        return Turn(out, calls, stop, usage)

    def step(self) -> Turn:
        url, headers, data = self.request()
        return self.take(*_request(url, data, headers, 300, "POST"))


# ---- OpenAI-compatible services (and Ollama / LM Studio) ------------------------------------
class OpenAIProvider:
    def __init__(self, base: str, key: str | None, model: str, label: str):
        self.base, self.key, self.model = base.rstrip("/"), key, model
        self.label = f"{label} {model}"

    def conversation(self, system: str, tools: list):
        return OpenAIConversation(self, system, tools)


class OpenAIConversation:
    def __init__(self, p: OpenAIProvider, system: str, tools: list):
        self.p = p
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.params}} for t in tools]
        self.messages: list = [{"role": "system", "content": system}]

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def add_results(self, results: list) -> None:
        for cid, text, err in results:
            self.messages.append({"role": "tool", "tool_call_id": cid, "content": ("ERROR: " if err else "") + text})

    def request(self) -> tuple:
        body = {"model": self.p.model, "messages": self.messages}
        if self.tools:
            body["tools"] = self.tools
        url = self.p.base + "/chat/completions"
        if url.startswith("http://") and not url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
            raise LLMError("a model service on the internet must use https://")
        headers = {"Content-Type": "application/json", "User-Agent": "pulse-argon"}
        if self.p.key:
            headers["Authorization"] = "Bearer " + self.p.key
        return url, headers, json.dumps(body).encode("utf-8")

    def take(self, status: int, text: str) -> Turn:
        data = _read_json(status, text, "the key you set" if IN_BROWSER else "the key you exported")
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("the service sent an answer Argon could not read")
        keep = {"role": "assistant", "content": msg.get("content") or ""}
        calls = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except ValueError:
                args = {"_invalid_json": raw}
            calls.append(ToolCall(tc.get("id") or f"call_{len(self.messages)}_{i}", fn.get("name", ""), args))
        if msg.get("tool_calls"):
            keep["tool_calls"] = [{"id": c.id, "type": "function",
                                   "function": {"name": c.name, "arguments": json.dumps(c.args)}} for c in calls]
        self.messages.append(keep)
        reason = choice.get("finish_reason")
        stop = "tools" if calls else {"length": "length", "content_filter": "refusal"}.get(reason, "end")
        u = data.get("usage") or {}
        cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0) if isinstance(u, dict) else 0
        usage = {"input": max(0, (u.get("prompt_tokens") or 0) - cached), "output": u.get("completion_tokens") or 0,
                 "cache_read": cached} if isinstance(u, dict) and u else {}
        return Turn((msg.get("content") or "").strip(), calls, stop, usage)

    def step(self) -> Turn:
        url, headers, data = self.request()
        return self.take(*_request(url, data, headers, 300, "POST"))


# ---- scripted answers (tests and demos without a model) ------------------------------------
class ScriptedProvider:
    """Replays turns from a JSON file: [{"text": "...", "calls": [{"name": ..., "args": {...}}]}, ...]."""

    def __init__(self, path: str):
        self.label = "scripted answers"
        try:
            with open(path, encoding="utf-8") as fh:
                self.turns = json.load(fh)
        except (OSError, ValueError) as e:
            raise LLMError(f"cannot read the script {path}: {e}")

    def conversation(self, system: str, tools: list):
        self.last_system = system
        return ScriptedConversation(list(self.turns))


class ScriptedConversation:
    def __init__(self, turns: list):
        self.turns = turns
        self.seen: list = []

    def add_user(self, text: str) -> None:
        self.seen.append(("user", text))

    def add_results(self, results: list) -> None:
        self.seen.append(("results", results))

    def step(self) -> Turn:
        if not self.turns:
            return Turn("(the script has no more answers)", [], "end")
        t = self.turns.pop(0)
        calls = [ToolCall(f"c{len(self.seen)}_{i}", c["name"], c.get("args", {})) for i, c in enumerate(t.get("calls", []))]
        return Turn(t.get("text", ""), calls, "tools" if calls else "end", dict(t.get("usage") or {}))
