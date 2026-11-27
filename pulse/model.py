"""AI model providers for `consult(...)` inside agent actions.

The verifier guarantees that every prompt reaching a provider is free of
confidential data and that every answer goes through the agent's constraints
and clinician sign-off. Providers only turn a prompt into a typed answer.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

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
    kind: str                 # "quantity" | "number" | "text" | "bool"
    units: dict | None = None

    def describe(self) -> str:
        if self.kind == "quantity":
            return f"a quantity in {format_units(self.units)}"
        return {"number": "a plain number", "text": "a short text", "bool": "true or false"}[self.kind]

    def allowed_units(self) -> list[str]:
        """Units of the same dimension as the expected one (simple unit expressions only)."""
        want = dims_of(self.units)
        same = [u for u in UNITS if dims_of({u: 1}) == want]
        expected = format_units(self.units)
        return same if expected in same else [expected] + same

    def schema(self) -> dict:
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


def to_pulse_value(data: dict, expect: Expect):
    """Validate a provider's JSON answer and convert it to a Pulse value + reason."""
    if not isinstance(data, dict) or "value" not in data:
        raise ModelError("the model's answer has no 'value'")
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ModelError("the model gave no reason for its answer")
    v = data["value"]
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
            try:
                self._client = anthropic.Anthropic()
            except anthropic.AnthropicError as e:
                raise ModelError(f"could not start the Anthropic client: {e}. "
                                 "Set ANTHROPIC_API_KEY, e.g.  export ANTHROPIC_API_KEY=sk-ant-...")
        return self._client

    def ask(self, prompt: str, expect: Expect) -> dict:
        import anthropic
        client = self.client()
        question = f"{prompt}\n\nAnswer with {expect.describe()}."
        try:
            response = client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",      # if a safety classifier declines, retry on a fallback model
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": question}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": expect.schema()},
                },
            )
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
        if response.stop_reason == "refusal":
            raise ModelError("the model declined to answer this question")
        if response.stop_reason == "max_tokens":
            raise ModelError("the model's answer was cut off")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ModelError("the model returned no answer")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ModelError("the model's answer was not valid JSON")


class ScriptedProvider:
    """Offline provider: returns answers from a JSON file, in order.

    The file holds a list like
      [{"value": 1050, "unit": "mg", "reason": "15 mg/kg loading dose"}]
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

    def ask(self, prompt: str, expect: Expect) -> dict:
        if not self.answers:
            raise ModelError(f"no more mock answers left in {self.path}")
        return self.answers.pop(0)
