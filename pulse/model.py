"""AI model providers for `consult(...)` inside agent actions.

The verifier guarantees that every prompt reaching a provider is free of
confidential data and that every answer goes through the agent's constraints
and clinician sign-off. Providers only turn a prompt into a typed answer.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable

from .units import UNITS, Quantity, dims_of, format_units

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = """You are a clinical decision-support component embedded in a program written in \
the Pulse language. Your answer is only a proposal: it will be checked by deterministic safety \
constraints and must be signed off by a clinician before anything reaches a patient.

Answer the question with a single value in the requested form. In "reason", give one or two \
sentences explaining how you reached the value, naming the inputs you used and the guideline or \
rule you applied. If the question cannot be answered safely from the information given, choose the \
most conservative value and say why in "reason". Patient data has been de-identified; do not ask \
for identifying details."""


class ModelError(Exception):
    """A model call failed or returned an unusable answer."""


@dataclass
class Expect:
    """What a consult() call expects back, derived from its `expect:` type."""
    kind: str                 # "quantity" | "number" | "text" | "bool" | "record"
    units: dict | None = None
    fields: list | None = None   # for "record": [(name, Expect, optional)]
    cls: str | None = None

    def describe(self) -> str:
        if self.kind == "quantity":
            return f"a quantity in {format_units(self.units)}"
        if self.kind == "record":
            return (f"a {self.cls} record with fields " + ", ".join(
                f"{n} ({ex.describe()}{', or null if not stated' if opt else ''})" for n, ex, opt in self.fields))
        return {"number": "a plain number", "text": "a short text", "bool": "true or false"}[self.kind]

    def allowed_units(self) -> list[str]:
        """Units of the same dimension as the expected one (simple unit expressions only)."""
        want = dims_of(self.units)
        from .units import UCUM_ALIASES
        same = [u for u in UNITS if dims_of({u: 1}) == want and u not in UCUM_ALIASES]
        expected = format_units(self.units)
        return same if expected in same else [expected] + same

    def value_schema(self) -> dict:
        if self.kind == "record":
            props = {}
            for n, ex, opt in self.fields:
                sub = ex.value_schema()
                props[n] = {"anyOf": [sub, {"type": "null"}]} if opt else sub
            return {"type": "object", "properties": props, "required": [n for n, _, _ in self.fields],
                    "additionalProperties": False}
        if self.kind == "quantity":
            return {"type": "object", "properties": {"value": {"type": "number"},
                                                     "unit": {"type": "string", "enum": self.allowed_units()}},
                    "required": ["value", "unit"], "additionalProperties": False}
        return {"number": {"type": "number"}, "text": {"type": "string"}, "bool": {"type": "boolean"}}[self.kind]

    def schema(self) -> dict:
        if self.kind == "record":
            return {"type": "object", "properties": {"value": self.value_schema(), "reason": {"type": "string"}},
                    "required": ["value", "reason"], "additionalProperties": False}
        value = {
            "quantity": {"type": "number"},
            "number": {"type": "number"},
            "text": {"type": "string"},
            "bool": {"type": "boolean"},
        }[self.kind]
        props = {"value": value}
        required = ["value"]
        if self.kind == "quantity":
            props["unit"] = {"type": "string", "enum": self.allowed_units()}
            required.append("unit")
        props["reason"] = {"type": "string"}
        required.append("reason")
        return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


@dataclass
class ToolSpec:
    """A top-level Pulse action that the model may call while answering a consult()."""
    name: str
    description: str
    params: list                       # [(name, Expect)]
    run: Callable                      # run(input: dict) -> (text, is_error)

    def schema(self) -> dict:
        props, required = {}, []
        for pname, ex in self.params:
            if ex.kind == "quantity":
                props[pname] = {"type": "object",
                                "properties": {"value": {"type": "number"},
                                               "unit": {"type": "string", "enum": ex.allowed_units()}},
                                "required": ["value", "unit"], "additionalProperties": False}
            else:
                props[pname] = {"number": {"type": "number"}, "text": {"type": "string"},
                                "bool": {"type": "boolean"}}[ex.kind]
            required.append(pname)
        return {"type": "object", "properties": props, "required": required, "additionalProperties": False}

    def api_tool(self) -> dict:
        return {"name": self.name, "description": self.description,
                "input_schema": self.schema(), "strict": True}


MAX_TOOL_ROUNDS = 10


def to_pulse_value(data: dict, expect: Expect):
    """Validate a provider's JSON answer and convert it to a Pulse value + reason."""
    if not isinstance(data, dict) or "value" not in data:
        raise ModelError("the model's answer has no 'value'")
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ModelError("the model gave no reason for its answer")
    v = data["value"]
    if expect.kind == "record":
        if not isinstance(v, dict):
            raise ModelError(f"expected a {expect.cls} record from the model, got {v!r}")
        out = {}
        for n, ex, opt in expect.fields:
            raw = v.get(n)
            if raw is None:
                out[n] = None
                continue
            if ex.kind == "quantity":
                if not isinstance(raw, dict):
                    raise ModelError(f"field '{n}' should be a value with a unit, got {raw!r}")
                item = {"value": raw.get("value"), "unit": raw.get("unit"), "reason": "field"}
            else:
                item = {"value": raw, "reason": "field"}
            try:
                out[n] = to_pulse_value(item, ex)[0]
            except ModelError as err:
                raise ModelError(f"field '{n}': {err}")
        return out, reason.strip()
    if expect.kind in ("quantity", "number"):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ModelError(f"expected a number from the model, got {v!r}")
        if expect.kind == "number":
            return Quantity(float(v)), reason.strip()
        unit_text = data.get("unit")
        from .parser import Parser
        from .lexer import tokenize
        try:
            units = Parser(tokenize(str(unit_text))).unit_expr()
        except Exception:
            raise ModelError(f"the model answered in an unknown unit {unit_text!r}")
        if dims_of(units) != dims_of(expect.units):
            raise ModelError(f"the model answered in {unit_text}, which is not {expect.describe()}")
        return Quantity(float(v), units).convert(expect.units), reason.strip()
    if expect.kind == "text":
        if not isinstance(v, str):
            raise ModelError(f"expected text from the model, got {v!r}")
        return v, reason.strip()
    if not isinstance(v, bool):
        raise ModelError(f"expected true/false from the model, got {v!r}")
    return v, reason.strip()


def model_timeout() -> float:
    """Seconds a consult() may wait for the model (PULSE_MODEL_TIMEOUT, default 60). A model that
    takes longer fails with ModelError, so a program's catch can route to a safe state."""
    try:
        t = float(os.environ.get("PULSE_MODEL_TIMEOUT", "60"))
    except ValueError:
        t = 60.0
    return t if t > 0 else 60.0


class AnthropicProvider:
    """Calls Claude through the official Anthropic SDK (`pip install anthropic`)."""

    def __init__(self, model: str | None = None, effort: str | None = None):
        self.model = model or os.environ.get("PULSE_MODEL") or DEFAULT_MODEL
        self.effort = effort or os.environ.get("PULSE_EFFORT") or "medium"
        self._client = None

    def name(self) -> str:
        return self.model

    def client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError:
                raise ModelError("consult() needs the Anthropic SDK: run  pip install anthropic  "
                                 "(or test offline with  pulse run --mock answers.json file.pulse)")
            if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
                raise ModelError("consult() needs an API key: set ANTHROPIC_API_KEY in this terminal "
                                 "(or test offline with  pulse run --mock answers.json file.pulse)")
            try:
                self._client = anthropic.Anthropic()
            except anthropic.AnthropicError as e:
                raise ModelError(f"could not start the Anthropic client: {e}. "
                                 "Set ANTHROPIC_API_KEY, e.g.  export ANTHROPIC_API_KEY=sk-ant-...")
        return self._client

    def ask(self, prompt: str, expect: Expect, tools: list | None = None) -> dict:
        tools = tools or []
        question = f"{prompt}\n\nAnswer with {expect.describe()}."
        if tools:
            question += ("\n\nYou may call the provided tools; they are deterministic Pulse actions. "
                         "Use them when they are relevant, then give your answer.")
        messages = [{"role": "user", "content": question}]
        by_name = {t.name: t for t in tools}
        for _ in range(MAX_TOOL_ROUNDS):
            response = self._create(messages, expect, tools)
            if response.stop_reason == "refusal":
                raise ModelError("the model declined to answer this question")
            if response.stop_reason == "max_tokens":
                raise ModelError("the model's answer was cut off")
            if response.stop_reason != "tool_use":
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                tool = by_name.get(block.name)
                if tool is None:
                    text, is_error = f"unknown tool {block.name}", True
                else:
                    text, is_error = tool.run(block.input)
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": text, "is_error": is_error})
            messages.append({"role": "user", "content": results})
        else:
            raise ModelError(f"the model kept calling tools for more than {MAX_TOOL_ROUNDS} rounds")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ModelError("the model returned no answer")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ModelError("the model's answer was not valid JSON")

    def _create(self, messages: list, expect: Expect, tools: list):
        import anthropic
        client = self.client()
        extra = {"tools": [t.api_tool() for t in tools]} if tools else {}
        try:
            return client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",      # if a safety classifier declines, retry on a fallback model
                system=SYSTEM_PROMPT,
                messages=messages,
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": expect.schema()},
                },
                timeout=model_timeout(),
                **extra,
            )
        except anthropic.APITimeoutError:
            raise ModelError(f"the model did not answer within {model_timeout():g} s (PULSE_MODEL_TIMEOUT)")
        except anthropic.AuthenticationError:
            raise ModelError("the API key was rejected. Check ANTHROPIC_API_KEY")
        except anthropic.PermissionDeniedError as e:
            raise ModelError(f"the API key cannot use {self.model}: {e.message}")
        except anthropic.NotFoundError:
            raise ModelError(f"model '{self.model}' was not found. Check PULSE_MODEL")
        except anthropic.RateLimitError:
            raise ModelError("rate limited by the API; wait a moment and run again")
        except anthropic.BadRequestError as e:
            raise ModelError(f"the API rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise ModelError(f"API error {e.status_code}: {e.message}")
        except anthropic.APIConnectionError:
            raise ModelError("could not reach the Anthropic API. Check your internet connection")


PROVIDER_NAMES = {"claude": "claude", "anthropic": "claude", "medgemma": "hf-space", "hf-space": "hf-space",
                  "huggingface": "hf-space"}


def default_provider():
    """The model behind consult() when no --mock file is given: Claude unless PULSE_MODEL_PROVIDER
    names another (medgemma / hf-space: a chat model on a Hugging Face Space, see hfspace.py)."""
    choice = (os.environ.get("PULSE_MODEL_PROVIDER") or "claude").strip().lower()
    kind = PROVIDER_NAMES.get(choice)
    if kind is None:
        raise ModelError(f"PULSE_MODEL_PROVIDER={choice!r} is not a model Pulse knows: use claude or medgemma")
    if kind == "hf-space":
        from .hfspace import HFSpaceProvider
        return HFSpaceProvider()
    return AnthropicProvider()


class ScriptedProvider:
    """Offline provider: returns answers from a JSON file, in order.

    The file holds a list like
      [{"value": 1050, "unit": "mg", "reason": "15 mg/kg loading dose"}]
    and may include tool calls before an answer:
      {"tool": "max_daily_dose", "input": {"weight": {"value": 16, "unit": "kg"}}}
    or a failure, to test what the program does when the model fails:
      {"error": "timeout"}   or   {"error": "the service is overloaded"}
    """

    def __init__(self, path: str):
        try:
            with open(path, encoding="utf-8") as fh:
                answers = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            raise ModelError(f"cannot read mock answers from {path}: {e}")
        if not isinstance(answers, list):
            raise ModelError(f"{path} must contain a JSON list of answers")
        self.answers = list(answers)
        self.path = path

    def name(self) -> str:
        return f"mock:{os.path.basename(self.path)}"

    def ask(self, prompt: str, expect: Expect, tools: list | None = None) -> dict:
        """Entries like {"tool": "name", "input": {...}} call that tool first, then the next entry answers."""
        by_name = {t.name: t for t in (tools or [])}
        while True:
            if not self.answers:
                raise ModelError(f"no more mock answers left in {self.path}")
            entry = self.answers.pop(0)
            if isinstance(entry, dict) and "tool" in entry:
                tool = by_name.get(entry["tool"])
                if tool is None:
                    raise ModelError(f"mock answer calls tool '{entry['tool']}', which this consult() does not offer")
                tool.run(entry.get("input", {}))
                continue
            if isinstance(entry, dict) and "error" in entry:     # a model that fails, for testing the cage
                if entry["error"] == "timeout":
                    raise ModelError(f"the model did not answer within {model_timeout():g} s (PULSE_MODEL_TIMEOUT)")
                raise ModelError(str(entry["error"]))
            return entry
