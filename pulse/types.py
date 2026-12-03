"""Static types used by the verification engine."""
from __future__ import annotations

from dataclasses import dataclass, field

from .units import Dims, dim_name, format_units


class T:
    def __str__(self) -> str:  # pragma: no cover
        return self.__class__.__name__


@dataclass(eq=False)
class NumT(T):
    dims: Dims = ()
    units: dict = field(default_factory=dict)   # representative units, for messages
    tag: str | None = None                      # nominal clinical type

    def __str__(self) -> str:
        if self.tag:
            return self.tag
        if self.units:
            return format_units(self.units)
        return "Number" if not self.dims else dim_name(self.dims)

    def describe(self) -> str:
        base = str(self)
        if self.dims:
            return f"{base} [{dim_name(self.dims)}]"
        return base


class _Simple(T):
    name = "?"

    def __str__(self) -> str:
        return self.name


class TextT(_Simple):
    name = "Text"


class IdT(TextT):
    """v2.20: a nominal text type, `type PatientId = Text;`. Plain text can be used where one is
    expected, and one can be used as text; two different ones never mix."""
    def __init__(self, tag: str):
        self.tag = tag

    def __str__(self) -> str:
        return self.tag


class BoolT(_Simple):
    name = "Bool"


class NoneT(_Simple):
    name = "None"


class AnyT(_Simple):
    """Used after an error so one mistake doesn't cascade into many."""
    name = "<error>"


TEXT, BOOL, NONE, ANY = TextT(), BoolT(), NoneT(), AnyT()
NUMBER = NumT()


@dataclass(eq=False)
class InstT(T):
    cls: str
    deid: bool = False

    def __str__(self) -> str:
        return f"Deidentified<{self.cls}>" if self.deid else self.cls


@dataclass(eq=False)
class ListT(T):
    elem: T

    def __str__(self) -> str:
        return f"List<{self.elem}>"


@dataclass(eq=False)
class ProposalT(T):
    inner: T
    source: object = None   # the agent action (MethodInfo) that produced it, when known

    def __str__(self) -> str:
        return f"Proposal<{self.inner}>"


@dataclass(eq=False)
class AgentT(T):
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(eq=False)
class ClassRefT(T):
    """The type of a bare class / agent / nominal type name (a constructor)."""
    name: str
    what: str  # "class" | "agent" | "nominal"

    def __str__(self) -> str:
        return f"<{self.what} {self.name}>"


@dataclass(eq=False)
class FuncT(T):
    name: str

    def __str__(self) -> str:
        return f"<action {self.name}>"


@dataclass(eq=False)
class MapT(T):
    key: T
    value: T

    def __str__(self) -> str:
        return f"Map<{self.key}, {self.value}>"


@dataclass(eq=False)
class AnswerT(T):
    """Result of consult(): .value (the expected type) and .reason (Text)."""
    inner: T

    def __str__(self) -> str:
        return f"ModelAnswer<{self.inner}>"


@dataclass(eq=False)
class EnumT(T):
    """enum Triage { emergency, priority, queue }"""
    name: str
    values: list = field(default_factory=list)

    def __str__(self) -> str:
        return self.name


class DateT(_Simple):
    name = "Date"


@dataclass(eq=False)
class CodeT(T):
    """A clinical code: ICD10, LOINC or SNOMED."""
    system: str

    def __str__(self) -> str:
        return self.system


DATE = DateT()


@dataclass(eq=False)
class ProtoT(T):
    """A value of any class (or agent) that follows the protocol."""
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(eq=False)
class SetT(T):
    elem: T

    def __str__(self) -> str:
        return f"Set<{self.elem}>"


@dataclass(eq=False)
class QueueT(T):
    elem: T

    def __str__(self) -> str:
        return f"Queue<{self.elem}>"
