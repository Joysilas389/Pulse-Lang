"""Shared names for every part of the checker: imports, the built-in name tables, the
symbol tables (Symbols, ClassInfo, ...) and small helpers."""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import ast as A
from ..errors import Diagnostic, did_you_mean
from ..types import CodeT, DateT, EnumT, DATE, ProtoT, SetT, QueueT, IdT
from ..types import (AnswerT, ANY, BOOL, NONE, NUMBER, TEXT, AgentT, AnyT, BoolT, ClassRefT, FuncT,
                    InstT, ListT, MapT, NoneT, NumT, ProposalT, T, TextT)
from ..units import UNITS, Quantity, combine, dims_of, dim_name, format_units

KNOWN_MODULES = {"security.privacy", "anatomy.oncology", "anatomy.cardiology",
                 "molecular.therapeutics", "ai.predictive", "clinic.pharmacy"}

CONSTANTS = {"HIPAA_SAFE_HARBOR": TEXT, "GDPR": TEXT}

BUILTINS = {"consult", "panel", "resolve", "print", "text", "pseudonymize", "declassify", "signoff", "administer", "round", "floor", "ceil", "min", "max",
            "abs", "audit_log", "verify_audit", "now", "wait", "doses_given", "total_given",
            "load", "form", "confirm", "load_fhir", "export_fhir", "same_patient",
            "extract", "mentions", "redact", "records", "save", "find", "id_of", "has_consent",
            "choose", "pick", "given_doses",
            # everyday tools (v1.1)
            "number", "is_number", "range", "sum", "sqrt", "pow", "ln", "exp", "log10", "erf", "lgamma",
            "read_text", "write_text", "append_text", "file_exists",
            "to_json", "from_json", "read_json", "write_json", "sha256",
            # dates and codes (v1.3)
            "date", "today", "age_years", "age_months", "age_days",
            # departments (v1.4)
            "refer", "handover", "inbox", "accept", "decline", "complete", "responsible", "find_by_id",
            # alerts (v1.5)
            "alert", "clear_alert", "alerts", "versions_of", "set", "queue",
            # v1.7: formatting, randomisation, clinical log, web services, HL7 v2
            "format", "random_int", "shuffle", "random_seed", "log", "http_get", "http_post",
            "hl7_field", "hl7_segments"}
ALERT_FUNCS = {"alert", "clear_alert", "alerts"}
ALERT_LEVELS = ("info", "warning", "urgent", "critical")
DEPT_FUNCS = {"refer", "handover", "inbox", "accept", "decline", "complete", "responsible"}
FILE_WRITERS = {"write_text", "append_text", "write_json"}
STD_METHODS = {
    "TextT": ["lower", "upper", "trim", "starts_with", "ends_with", "index_of", "replace", "split", "substring", "is_empty",
              "matches", "find_all", "replace_all"],
    "ListT": ["is_empty", "first", "last", "index_of", "remove_at", "insert", "sort", "reverse", "clear", "slice", "join",
              "filter", "map", "any", "all", "count", "sort_by"],
    "SetT": ["add", "contains", "remove", "values", "is_empty"],
    "QueueT": ["push", "pop", "peek", "values", "is_empty"],
    "MapT": ["is_empty", "put"],
}
# Java / PHP spellings of the same methods
METHOD_ALIASES = {"startsWith": "starts_with", "endsWith": "ends_with", "indexOf": "index_of",
                  "isEmpty": "is_empty", "removeAt": "remove_at", "toLowerCase": "lower",
                  "toUpperCase": "upper", "toUpper": "upper", "toLower": "lower",
                  "replaceAll": "replace_all", "findAll": "find_all"}
STDLIB_FUNCS = {"number", "is_number", "range", "sum", "sqrt", "pow", "ln", "exp", "log10", "erf", "lgamma", "read_text", "write_text",
                "append_text", "file_exists", "to_json", "from_json", "read_json", "write_json", "sha256",
                "date", "today", "age_years", "age_months", "age_days",
                "format", "random_int", "shuffle", "random_seed", "log", "http_get", "http_post",
                "hl7_field", "hl7_segments"}
LOG_LEVELS = ("debug", "info", "warning", "error")
RANDOM_FUNCS = {"random_int", "shuffle", "random_seed"}
HTTP_FUNCS = {"http_get", "http_post"}
# HL7 v2 segments that identify a person: values read from them are confidential.
HL7_PHI_SEGMENTS = {"PID", "PD1", "NK1", "GT1", "IN1", "IN2", "MRG", "PV1"}


# ---- symbol tables (shared with the interpreter) ------------------------
@dataclass
class FieldInfo:
    name: str
    type: T
    confidential: bool
    decl: A.FieldDecl


@dataclass
class MethodInfo:
    name: str
    params: list            # [(name, T)]
    ret: T
    decl: A.ActionDecl
    owner: str              # class / agent name, or "" for top-level actions
    returns_taint: bool | None = None   # computed lazily


@dataclass
class ClassInfo:
    name: str
    parent: str | None
    decl: A.ClassDecl
    fields: dict = field(default_factory=dict)     # own + inherited, in order
    methods: dict = field(default_factory=dict)    # own + inherited

    @property
    def has_phi(self) -> bool:
        return any(f.confidential for f in self.fields.values())


@dataclass
class ConstraintInfo:
    name: str
    param: str
    type: T
    decl: A.ConstraintDecl
    context: list = field(default_factory=list)   # [(name, T)] bound from the agent action's inputs


@dataclass
class AgentInfo:
    name: str
    decl: A.AgentDecl
    methods: dict = field(default_factory=dict)
    constraints: list = field(default_factory=list)
    reviews: list = field(default_factory=list)    # ConstraintInfo-shaped


@dataclass
class Symbols:
    classes: dict = field(default_factory=dict)
    agents: dict = field(default_factory=dict)
    nominals: dict = field(default_factory=dict)   # name -> NumT
    functions: dict = field(default_factory=dict)  # top-level actions
    enums: dict = field(default_factory=dict)      # name -> EnumT
    departments: dict = field(default_factory=dict)  # name -> DepartmentDecl
    handlers: dict = field(default_factory=dict)   # event -> [OnDecl]
    protocols: dict = field(default_factory=dict)  # name -> ProtocolDecl
    tests: list = field(default_factory=list)      # TestDecl
    top_vars: dict = field(default_factory=dict)   # name -> (type text, confidential?) after top level
    decls: list = field(default_factory=list)      # (name, T, line, file) of every variable, for Argon's completion
    declassified: list = field(default_factory=list)  # (file, line, col, reason) of every declassify(), for pulse audit
    tainted: set = field(default_factory=set)      # (name, line, file) of variables holding confidential data, for Argon
    local_decls: list = field(default_factory=list)  # (file, line, col, name) of every local declaration, for editor tools


@dataclass
class Var:
    type: T
    taint: bool
    const: bool = False
    raw: bool = False      # holds a confidential field as it is (declassify() refuses it)
    decl: tuple | None = None   # (file, line, col, name) where it was declared, for editor tools


@dataclass
class Ctx:
    ret: T | None = None           # expected return type (None = top level)
    fn_name: str = ""
    self_type: T | None = None
    in_agent: bool = False
    in_constraint: bool = False
    in_review: bool = False
    pc_taint: bool = False         # inside a branch whose condition depends on PHI
    returned_taint: bool = False
    loop_depth: int = 0
    dose_type: T | None = None     # inside a constraint: the type of the proposed value




def _const_eval(n, env):
    """Work out a 'requires' condition from numbers written in the call. Returns True, False,
    a Quantity, or None when it depends on something only known while running."""
    if isinstance(n, A.Num):
        return Quantity(n.value, dict(n.units or {}))
    if isinstance(n, A.Bool):
        return n.value
    if isinstance(n, A.Name):
        return env.get(n.name)
    if isinstance(n, A.Unary):
        v = _const_eval(n.expr, env)
        if v is None:
            return None
        if n.op == "not":
            return (not v) if isinstance(v, bool) else None
        return Quantity(-v.value, v.units) if isinstance(v, Quantity) else None
    if isinstance(n, A.Binary):
        if n.op in ("and", "or"):
            a, b = _const_eval(n.left, env), _const_eval(n.right, env)
            if n.op == "and":
                if a is False or b is False:
                    return False
                return True if a is True and b is True else None
            if a is True or b is True:
                return True
            return False if a is False and b is False else None
        a, b = _const_eval(n.left, env), _const_eval(n.right, env)
        if not isinstance(a, Quantity) or not isinstance(b, Quantity):
            return None
        if dims_of(a.units) != dims_of(b.units):
            return None
        x, y = a.si(), b.si()
        if n.op == "+":
            return Quantity(a.value + b.convert(a.units).value, a.units)
        if n.op == "-":
            return Quantity(a.value - b.convert(a.units).value, a.units)
        same = abs(x - y) <= 1e-12 * max(abs(x), abs(y))
        ops = {"<": x < y and not same, "<=": x <= y or same, ">": x > y and not same, ">=": x >= y or same,
               "==": same, "!=": not same}
        return ops.get(n.op)
    return None


def _fhir_problems(checker, ci, item: bool = False) -> list:
    """Static checks for load_fhir(): every field needs a known source of the right kind."""
    import re
    from .. import fhir as F
    problems = []
    sources = {}
    for fi in ci.fields.values():
        src = F.source_of(fi)
        sources[fi.name] = src
        node = fi.decl
        if src is None:
            if fi.decl.default is None:
                problems.append((node, f"field '{ci.name}.{fi.name}' has no FHIR source",
                                 'add e.g. fhir "29463-7" (a LOINC code) or fhir "Patient.name", or a default value'))
            continue
        is_code = re.fullmatch(r"\d{1,7}-\d", src) is not None
        if not is_code and src not in F.ALL_PATHS:
            problems.append((node, f"'{src}' is not a FHIR source Pulse knows",
                             "use a LOINC code like \"8310-5\", or one of: " + ", ".join(sorted(F.ALL_PATHS))))
            continue
        t = fi.type
        if src == "Claim.item":
            if not (isinstance(t, ListT) and isinstance(t.elem, InstT)):
                problems.append((node, "a Claim.item field must be a List of a class, e.g. items: List<ClaimItem>", None))
            else:
                problems += _fhir_problems(checker, checker.syms.classes[t.elem.cls], item=True)
            continue
        numeric = is_code or src in ("Patient.age", "Claim.total", "item.quantity", "item.unitPrice",
                                     "item.net", "MedicationAdministration.dose")
        if numeric and not isinstance(t, (NumT, TextT)):
            problems.append((node, f"'{src}' is a number or quantity, but '{fi.name}' is {t}", None))
        if not numeric and not isinstance(t, TextT):
            problems.append((node, f"'{src}' is text, but '{fi.name}' is {t}", None))
        if src in ("Patient.name", "Patient.identifier", "Patient.birthDate", "Claim.patient",
                   "MedicationAdministration.patient") and not fi.confidential:
            problems.append((node, f"'{fi.name}' reads {src}, which identifies the patient: mark it confidential",
                             f"write: confidential {fi.name}: Text"))
    if not problems:
        try:
            kind = F.resource_kind(sources.values())
            if item and kind != "item":
                problems.append((ci.decl, f"{ci.name} is used for claim items, so its fields must read item.* sources", None))
            if not item and kind == "item":
                problems.append((ci.decl, f"{ci.name} reads claim item fields; load the Claim class instead", None))
        except F.FhirError as err:
            problems.append((ci.decl, f"{ci.name}: {err}", "a class is built from one kind of FHIR record"))
    return problems
