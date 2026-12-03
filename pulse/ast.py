"""AST node definitions."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Node:
    line: int
    col: int


# ---- types -------------------------------------------------------------
@dataclass
class TypeRef(Node):
    kind: str                    # "unit" | "name" | "generic"
    name: str = ""
    units: dict = field(default_factory=dict)
    args: list = field(default_factory=list)

    def __str__(self) -> str:
        from .units import format_units
        if self.kind == "unit":
            return format_units(self.units)
        if self.kind == "generic":
            return f"{self.name}<{', '.join(map(str, self.args))}>"
        return self.name


# ---- declarations ------------------------------------------------------
@dataclass
class Program(Node):
    items: list


@dataclass
class Import(Node):
    path: str


@dataclass
class TypeDecl(Node):
    name: str
    base: TypeRef


@dataclass
class Param(Node):
    name: str
    type: TypeRef
    default: Any = None


@dataclass
class FieldDecl(Node):
    name: str
    type: TypeRef
    confidential: bool = False
    limit_lo: Any = None
    limit_hi: Any = None
    default: Any = None
    fhir: str | None = None      # where load_fhir() reads it: a LOINC code or "Patient.<field>"
    private: bool = False
    doc: str | None = None


@dataclass
class ActionDecl(Node):
    name: str
    params: list
    ret: TypeRef | None
    body: list
    api: bool = False                               # 'api function': callable over HTTP / pulse call
    api_roles: list = field(default_factory=list)   # 'for "Doctor", "Nurse"': staff roles allowed
    private: bool = False
    doc: str | None = None
    requires: list = field(default_factory=list)    # v2.7 contracts: Contract nodes checked on entry
    ensures: list = field(default_factory=list)     # ... and on every return ('result' is the value)


@dataclass
class ClassDecl(Node):
    name: str
    parent: str | None
    fields: list
    methods: list
    follows: list = field(default_factory=list)    # protocols
    doc: str | None = None
    invariants: list = field(default_factory=list)  # v2.7: Contract nodes true of every object
    machine: Any = None                             # v2.7: the MachineDecl this class was made from


@dataclass
class ConstraintDecl(Node):
    name: str
    param: Param
    body: list
    context: list = field(default_factory=list)   # extra params, bound from the agent action's inputs


@dataclass
class AgentDecl(Node):
    name: str
    methods: list
    constraints: list
    reviews: list = field(default_factory=list)   # ConstraintDecl-shaped review blocks
    signoff_roles: list = field(default_factory=list)   # `signoff by "Doctor", ...`; empty = anyone
    follows: list = field(default_factory=list)
    doc: str | None = None
    uses: list = field(default_factory=list)     # Name nodes: the tools its consult() calls may offer (v2.18)


# ---- statements --------------------------------------------------------
@dataclass
class Let(Node):
    name: str
    type: TypeRef | None
    expr: Any
    const: bool = False


@dataclass
class Assign(Node):
    target: Any
    expr: Any


@dataclass
class If(Node):
    cond: Any
    then: list
    els: list | None


@dataclass
class For(Node):
    var: str
    iter: Any
    body: list
    value_var: str | None = None     # foreach (map as key => value)


@dataclass
class Return(Node):
    expr: Any
    because: Any = None


@dataclass
class Object(Node):
    """`object "reason"` inside a review: this specialist objects to the proposal."""
    message: Any


@dataclass
class Require(Node):
    cond: Any
    message: Any


@dataclass
class ExprStmt(Node):
    expr: Any


# ---- expressions -------------------------------------------------------
@dataclass
class Num(Node):
    value: float
    units: dict | None = None


@dataclass
class Str(Node):
    value: str


@dataclass
class Bool(Node):
    value: bool


@dataclass
class NoneLit(Node):
    pass


@dataclass
class Name(Node):
    name: str


@dataclass
class SelfRef(Node):
    pass


@dataclass
class SuperRef(Node):
    """`super` (Java) or `parent::` (PHP): the parent class's version of a method."""
    pass


@dataclass
class ListLit(Node):
    items: list


@dataclass
class Binary(Node):
    op: str
    left: Any
    right: Any


@dataclass
class Unary(Node):
    op: str
    expr: Any


@dataclass
class Member(Node):
    obj: Any
    name: str


@dataclass
class Call(Node):
    func: Any
    args: list
    kwargs: dict   # name -> expr (insertion ordered)


@dataclass
class Index(Node):
    obj: Any
    index: Any


@dataclass
class UnitConv(Node):
    obj: Any
    units: dict


@dataclass
class Interp(Node):
    parts: list    # str or expression nodes


@dataclass
class MapLit(Node):
    entries: list  # [(key_expr, value_expr)]


@dataclass
class While(Node):
    cond: Any
    body: list


@dataclass
class Break(Node):
    pass


@dataclass
class Continue(Node):
    pass


@dataclass
class FileImport(Node):
    path: str


@dataclass
class Consult(Node):
    prompt: Any
    expect: TypeRef
    tools: list = field(default_factory=list)   # Name nodes of top-level actions the model may call


# ---- Java / PHP style statements (v1.0) ---------------------------------
@dataclass
class ForC(Node):
    """for (init; cond; update) { body }"""
    init: Any
    cond: Any
    update: Any
    body: list


@dataclass
class Try(Node):
    body: list
    var: str | None
    handler: list | None
    final: list | None


@dataclass
class Throw(Node):
    expr: Any


@dataclass
class Ternary(Node):
    cond: Any
    then: Any
    els: Any


@dataclass
class TypeExpr(Node):
    """A type written as an argument, e.g. from_json(text, as: List<Child>)."""
    type: Any


# ---- v1.3: language topics ----------------------------------------------
@dataclass
class EnumDecl(Node):
    name: str
    values: list


@dataclass
class Switch(Node):
    subject: Any
    cases: list            # [(labels: list, body: list)]
    default: list | None


@dataclass
class TestDecl(Node):
    name: str
    body: list


@dataclass
class Assert(Node):
    cond: Any
    message: Any = None


@dataclass
class AssertThrows(Node):
    kind: str
    body: list = field(default_factory=list)


@dataclass
class DepartmentDecl(Node):
    name: str
    roles: list
    agents: list


# ---- v1.5: events -----------------------------------------------------------
@dataclass
class OnDecl(Node):
    event: str
    params: list           # 1 or 2 Params: the value, and optionally the earlier values
    cond: Any
    body: list


@dataclass
class Emit(Node):
    event: str
    expr: Any


# ---- v1.7 -------------------------------------------------------------------
@dataclass
class ProtocolDecl(Node):
    """protocol SepsisProtocol { function screen(Deidentified<Child> c): Text; }"""
    name: str
    methods: list          # ActionDecl with body None
    doc: str | None = None


@dataclass
class Lambda(Node):
    params: list           # [(name, TypeRef | None)]
    body: Any


# ---- v2.7: engineering ------------------------------------------------------
@dataclass
class Pattern(Node):
    """One pattern of a match arm: a value (`emergency`, `"R50.9"`, `3`), a range
    (`9 bpm .. 11 bpm`, or `9 bpm ..< 12 bpm` without its top) or a comparison (`< 9 bpm`)."""
    kind: str                # "value" | "range" | "cmp"
    value: Any = None        # the value, or the comparison's right side
    op: str = ""             # cmp: < <= > >=
    lo: Any = None
    hi: Any = None
    open_hi: bool = False    # range written with ..<


@dataclass
class MatchArm(Node):
    patterns: list
    body: Any


@dataclass
class Match(Node):
    """match subject { pattern, ... -> value  ...  else -> value }  (an expression)"""
    subject: Any
    arms: list
    default: Any = None


@dataclass
class Contract(Node):
    """requires / ensures on a function, invariant in a class."""
    kind: str                # "requires" | "ensures" | "invariant"
    cond: Any
    message: Any = None
    text: str = ""           # the condition as written, for the error message


@dataclass
class Fail(Node):
    """Stop with an error of a given kind (made by the compiler, e.g. for state machines)."""
    kind: str
    message: Any


@dataclass
class Retry(Node):
    """retry 3 times every 2 s backoff 2 { ... } else (e) { ... }"""
    times: Any
    every: Any
    backoff: Any
    body: list
    var: str | None = None
    fallback: list | None = None


@dataclass
class UnitDecl(Node):
    """unit gtt = 0.05 mL;   or   unit tablet;  (a new kind of count)"""
    name: str
    value: Any = None


@dataclass
class RequirementDecl(Node):
    """requirement DOSE_CAP "A single dose is never above 1 g" risk high;  (v2.10 traceability)"""
    name: str
    text: str
    risk: str = "medium"
    source: str | None = None


@dataclass
class HazardDecl(Node):
    """hazard OVERDOSE "Liver damage from too much paracetamol" severity critical mitigated by DOSE_CAP;"""
    name: str
    text: str
    severity: str = "serious"
    mitigations: list = field(default_factory=list)   # [(requirement name, line, col)]


@dataclass
class MachineEvent(Node):
    name: str
    params: list
    sources: list            # state names; ["*"] for any state
    target: str
    guard: Any = None
    body: list | None = None


@dataclass
class MachineDecl(Node):
    """machine Infusion { states idle, running, done; final done; event start: idle -> running ... }"""
    name: str
    states: list             # [(name, line, col)]
    finals: list
    events: list             # MachineEvent
    fields: list
    methods: list
    enter: dict = field(default_factory=dict)   # state -> statements run on entering it
    doc: str | None = None
    safe: tuple | None = None       # v2.19: (state, line, col) that fault() latches
    watchdog: tuple | None = None   # v2.19: (milliseconds, line, col)
