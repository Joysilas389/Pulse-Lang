"""The Pulse Verification Engine.

Runs before any code executes and rejects programs that:
  * mix incompatible clinical units (mg + mL, comparing mg to a bare number, ...)
  * swap nominal clinical types (SystolicBP vs DiastolicBP)
  * leak `confidential` PHI to an output sink, directly or via an implicit flow
  * hand raw (non-deidentified) patient data to an AI `agent`
  * return agent output without a reasoning trace (`because`)
  * expose an agent output type that no `constraint` guards
  * violate declared physiological `limit`s with a literal value
plus ordinary type errors (unknown names/fields, wrong argument types, missing returns).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ast as A
from .errors import Diagnostic, did_you_mean
from .types import CodeT, DateT, EnumT, DATE, ProtoT, SetT, QueueT
from .types import (AnswerT, ANY, BOOL, NONE, NUMBER, TEXT, AgentT, AnyT, BoolT, ClassRefT, FuncT,
                    InstT, ListT, MapT, NoneT, NumT, ProposalT, T, TextT)
from .units import UNITS, Quantity, combine, dims_of, dim_name, format_units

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


class Checker:
    def __init__(self) -> None:
        self.diags: list[Diagnostic] = []
        self.syms = Symbols()
        self.scopes: list[dict[str, Var]] = []
        self.ctx = Ctx()
        self.summaries: dict = {}
        self.summary_stack: set = set()
        self.in_progress: set = set()
        self.analysis_stack: list = []     # methods being analysed, outermost first
        self.dependents: dict = {}         # id(method) -> methods that used its provisional result
        self.conf_reads: set = set()       # id() of member reads of confidential fields (for declassify)

    # ---- diagnostics ----------------------------------------------------
    def err(self, node, kind: str, msg: str, hint: str | None = None) -> None:
        self.diags.append(Diagnostic(kind, msg, node.line, node.col, hint, file=getattr(node, "file", None)))

    def warn(self, node, kind: str, msg: str, hint: str | None = None) -> None:
        self.diags.append(Diagnostic(kind, msg, node.line, node.col, hint, "warning",
                                     file=getattr(node, "file", None)))

    def visible_names(self) -> list:
        names = [n for sc in self.scopes for n in sc]
        names += list(self.syms.classes) + list(self.syms.agents) + list(self.syms.nominals)
        names += list(self.syms.functions) + list(BUILTINS) + list(CONSTANTS)
        return names

    # ---- entry point -----------------------------------------------------
    def check(self, prog: A.Program) -> tuple[list[Diagnostic], Symbols]:
        self.collect(prog)
        self.scopes = [{}]
        for d in self.syms.departments.values():
            for a in d.agents:
                if a.value not in self.syms.agents:
                    self.err(a, "NameError", f"department {d.name} lists unknown agent '{a.value}'",
                             did_you_mean(a.value, self.syms.agents))
        self.global_consts = {}
        self.global_const_values = {}
        for item in prog.items:                 # top-level constants are visible everywhere
            if isinstance(item, A.Let) and item.const:
                self.s_Let(item)
                self.global_consts[item.name] = self.scopes[0].pop(item.name)
                q = self.const_value(item.expr)
                if q is not None:
                    self.global_const_values[item.name] = q
        self.scopes = [{}]
        # class methods first so their taint summaries exist before use
        for ci in self.syms.classes.values():
            for m in ci.decl.methods:
                self.check_method(ci.methods[m.name], InstT(ci.name))
            self.check_invariants(ci)
        for fn in self.syms.functions.values():
            self.check_method(fn, None)
            if fn.decl.api:
                self.check_api(fn)
        for ag in self.syms.agents.values():
            self.check_agent(ag)
            self.check_reviews(ag)
        for hs in self.syms.handlers.values():
            for h in hs:
                self.check_handler(h, hs[0])
        self.check_protocols()
        for item in prog.items:
            if not isinstance(item, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport, A.EnumDecl, A.TestDecl, A.DepartmentDecl, A.OnDecl, A.ProtocolDecl, A.UnitDecl)) and not (isinstance(item, A.Let) and item.const):
                self.stmt(item)
        # for the Argon simulator: which top-level variables may be shown
        self.syms.top_vars = {n: (str(v.type), bool(v.taint)) for n, v in self.scopes[0].items()}
        for t in self.syms.tests:
            saved = self.scopes
            self.scopes = [{}]
            self.block(t.body)
            self.scopes = saved
        return self.diags, self.syms

    # ---- pass 1: declarations -------------------------------------------
    def collect(self, prog: A.Program) -> None:
        decls = {}
        for item in prog.items:
            if isinstance(item, A.Import):
                if item.path not in KNOWN_MODULES:
                    self.warn(item, "Import", f"module '{item.path}' is not available in this prototype; ignored")
            elif isinstance(item, A.TestDecl):
                self.syms.tests.append(item)
            elif isinstance(item, A.ProtocolDecl):
                if item.name in self.syms.protocols or item.name in decls:
                    self.err(item, "NameError", f"'{item.name}' is already defined")
                    continue
                self.syms.protocols[item.name] = item
            elif isinstance(item, A.OnDecl):
                self.syms.handlers.setdefault(item.event, []).append(item)
            elif isinstance(item, A.DepartmentDecl):
                if item.name in self.syms.departments or item.name in decls:
                    self.err(item, "NameError", f"'{item.name}' is already defined")
                    continue
                self.syms.departments[item.name] = item
            elif isinstance(item, (A.ClassDecl, A.AgentDecl, A.TypeDecl, A.ActionDecl, A.EnumDecl)):
                if item.name in decls or item.name in BUILTINS or item.name in CONSTANTS:
                    self.err(item, "NameError", f"'{item.name}' is already defined")
                    continue
                decls[item.name] = item
        for d in decls.values():
            if isinstance(d, A.EnumDecl):
                self.syms.enums[d.name] = EnumT(d.name, list(d.values))
        if self.syms.departments:
            if "Department" in self.syms.enums:
                self.err(decls["Department"], "NameError", "'Department' is the type of departments; rename this enum")
            self.syms.enums["Department"] = EnumT("Department", list(self.syms.departments))
        # nominal types first (others may refer to them)
        for d in decls.values():
            if isinstance(d, A.TypeDecl):
                base = self.resolve(d.base)
                if not isinstance(base, NumT) or isinstance(base, AnyT):
                    self.err(d, "TypeError", f"nominal type '{d.name}' must be based on a unit, e.g. 'type {d.name} = mmHg'")
                    continue
                self.syms.nominals[d.name] = NumT(base.dims, base.units, d.name)
        for d in decls.values():
            if isinstance(d, A.ClassDecl):
                self.syms.classes[d.name] = ClassInfo(d.name, d.parent, d)
            elif isinstance(d, A.AgentDecl):
                self.syms.agents[d.name] = AgentInfo(d.name, d)
        # resolve class hierarchy (parents first)
        done: set[str] = set()

        def build(ci: ClassInfo, stack: tuple = ()) -> None:
            if ci.name in done:
                return
            if ci.name in stack:
                self.err(ci.decl, "TypeError", f"class '{ci.name}' inherits from itself")
                done.add(ci.name)
                return
            if ci.parent:
                parent = self.syms.classes.get(ci.parent)
                if parent is None:
                    self.err(ci.decl, "NameError", f"unknown parent class '{ci.parent}'",
                             did_you_mean(ci.parent, self.syms.classes))
                else:
                    build(parent, stack + (ci.name,))
                    ci.fields.update(parent.fields)
                    ci.methods.update(parent.methods)
            for f in ci.decl.fields:
                ci.fields[f.name] =FieldInfo(f.name, self.resolve(f.type), f.confidential, f)
            for m in ci.decl.methods:
                ci.methods[m.name] = self.method_info(m, ci.name)
            done.add(ci.name)

        for ci in self.syms.classes.values():
            build(ci)
        for ag in self.syms.agents.values():
            for m in ag.decl.methods:
                ag.methods[m.name] = self.method_info(m, ag.name)
            for c in ag.decl.constraints:
                ctx_params = [(p.name, self.resolve(p.type)) for p in c.context]
                ag.constraints.append(ConstraintInfo(c.name, c.param.name, self.resolve(c.param.type), c, ctx_params))
            for r in ag.decl.reviews:
                ctx_params = [(p.name, self.resolve(p.type)) for p in r.context]
                ag.reviews.append(ConstraintInfo(r.name, r.param.name, self.resolve(r.param.type), r, ctx_params))
        for d in decls.values():
            if isinstance(d, A.ActionDecl):
                self.syms.functions[d.name] = self.method_info(d, "")

    def method_info(self, m: A.ActionDecl, owner: str) -> MethodInfo:
        names = set()
        params = []
        for p in m.params:
            if p.name in names:
                self.err(p, "NameError", f"duplicate parameter '{p.name}'")
            names.add(p.name)
            params.append((p.name, self.resolve(p.type)))
        ret = self.resolve(m.ret) if m.ret else NONE
        return MethodInfo(m.name, params, ret, m, owner)

    def resolve(self, tr: A.TypeRef) -> T:
        if tr.kind == "unit":
            return NumT(dims_of(tr.units), dict(tr.units))
        if tr.kind == "generic":
            if tr.name == "List" and len(tr.args) == 1:
                return ListT(self.resolve(tr.args[0]))
            if tr.name == "Map" and len(tr.args) == 2:
                k = self.resolve(tr.args[0])
                if not isinstance(k, (TextT, NumT, AnyT)):
                    self.err(tr.args[0], "TypeError", f"map keys must be Text or a Number, got {k}")
                return MapT(k, self.resolve(tr.args[1]))
            if tr.name == "Set" and len(tr.args) == 1:
                return SetT(self.resolve(tr.args[0]))
            if tr.name == "Queue" and len(tr.args) == 1:
                return QueueT(self.resolve(tr.args[0]))
            if tr.name == "Proposal" and len(tr.args) == 1:
                return ProposalT(self.resolve(tr.args[0]))
            if tr.name == "Deidentified" and len(tr.args) == 1:
                inner = tr.args[0]
                if inner.kind == "name" and inner.name in self.syms.classes:
                    return InstT(inner.name, deid=True)
                self.err(tr, "TypeError", f"Deidentified<...> needs a class, got '{inner}'")
                return ANY
            self.err(tr, "TypeError", f"unknown generic type '{tr}'")
            return ANY
        simple = {"Number": NUMBER, "Text": TEXT, "Bool": BOOL, "None": NONE, "Date": DATE}
        if tr.name in simple:
            return simple[tr.name]
        if tr.name in self.syms.enums:
            return self.syms.enums[tr.name]
        if tr.name in self.syms.protocols:
            return ProtoT(tr.name)
        if tr.name in ("ICD10", "ICD11", "LOINC", "SNOMED"):
            return CodeT(tr.name)
        if tr.name in self.syms.nominals:
            return self.syms.nominals[tr.name]
        if tr.name in self.syms.classes:
            return InstT(tr.name)
        if tr.name in self.syms.agents:
            return AgentT(tr.name)
        known = ["Number", "Text", "Bool", "List", "Map", "Proposal", "Deidentified"]
        known += list(self.syms.nominals) + list(self.syms.classes) + list(self.syms.agents) + list(UNITS)
        self.err(tr, "NameError", f"unknown type '{tr.name}'", did_you_mean(tr.name, known))
        return ANY

    # ---- type relations ---------------------------------------------------
    def class_follows(self, cls: str, proto: str) -> bool:
        while cls:
            ci = self.syms.classes.get(cls)
            if ci is None:
                return False
            if proto in [f.value for f in ci.decl.follows]:
                return True
            cls = ci.parent
        return False

    def proto_implementers(self, proto: str):
        classes = [c for c in self.syms.classes if self.class_follows(c, proto)]
        agents = [a for a, ag in self.syms.agents.items() if proto in [f.value for f in ag.decl.follows]]
        return classes, agents

    def check_protocols(self) -> None:
        for pname, pd in self.syms.protocols.items():
            seen = set()
            for m in pd.methods:
                if m.name in seen:
                    self.err(m, "NameError", f"protocol {pname} lists '{m.name}' twice")
                seen.add(m.name)
            classes, agents = self.proto_implementers(pname)
            if classes and agents:
                self.err(pd, "TypeError", f"protocol {pname} is followed by both classes and agents; use one kind")
        owners = [(ci.decl, ci.methods, "class") for ci in self.syms.classes.values()] + \
                 [(ag.decl, ag.methods, "agent") for ag in self.syms.agents.values()]
        for decl, methods, kind in owners:
            for f in decl.follows:
                pd = self.syms.protocols.get(f.value)
                if pd is None:
                    self.err(f, "NameError", f"unknown protocol '{f.value}'", did_you_mean(f.value, self.syms.protocols))
                    continue
                for sig in pd.methods:
                    mi = methods.get(sig.name)
                    if mi is None:
                        self.err(f, "ProtocolError", f"{decl.name} follows {pd.name} but has no '{sig.name}'",
                                 f"add: function {sig.name}(...) as declared in protocol {pd.name}")
                        continue
                    want_params = [self.resolve(p.type) for p in sig.params]
                    want_ret = self.resolve(sig.ret) if sig.ret is not None else NONE
                    got = [t for _, t in mi.params]
                    same = len(got) == len(want_params) and all(
                        self.assignable(a, b) and self.assignable(b, a) for a, b in zip(got, want_params))
                    if not same or not (self.assignable(want_ret, mi.ret) and self.assignable(mi.ret, want_ret)):
                        self.err(mi.decl, "ProtocolError",
                                 f"{decl.name}.{sig.name} does not match protocol {pd.name}",
                                 f"expected ({', '.join(str(t) for t in want_params)}) -> {want_ret}")

    def is_subclass(self, sub: str, sup: str) -> bool:
        while sub:
            if sub == sup:
                return True
            ci = self.syms.classes.get(sub)
            sub = ci.parent if ci else None
        return False

    def assignable(self, target: T, src: T) -> bool:
        if isinstance(target, AnyT) or isinstance(src, AnyT):
            return True
        if isinstance(target, NumT) and isinstance(src, NumT):
            if target.dims != src.dims:
                return False
            return target.tag is None or src.tag is None or target.tag == src.tag
        if isinstance(target, InstT) and isinstance(src, InstT):
            return target.deid == src.deid and self.is_subclass(src.cls, target.cls)
        if isinstance(target, ListT) and isinstance(src, ListT):
            return self.assignable(target.elem, src.elem)
        if isinstance(target, MapT) and isinstance(src, MapT):
            return self.assignable(target.key, src.key) and self.assignable(target.value, src.value)
        if isinstance(target, ProposalT) and isinstance(src, ProposalT):
            return self.assignable(target.inner, src.inner)
        if isinstance(target, AgentT) and isinstance(src, AgentT):
            return target.name == src.name
        if isinstance(target, EnumT) and isinstance(src, EnumT):
            return target.name == src.name
        if isinstance(target, ProtoT):
            if isinstance(src, ProtoT):
                return src.name == target.name
            if isinstance(src, InstT) and not src.deid:
                return self.class_follows(src.cls, target.name)
            if isinstance(src, AgentT):
                return target.name in [f.value for f in self.syms.agents[src.name].decl.follows]
            return False
        if isinstance(target, (SetT, QueueT)) and type(src) is type(target):
            return self.assignable(target.elem, src.elem)
        if isinstance(target, CodeT) and isinstance(src, CodeT):
            return target.system == src.system
        return type(target) is type(src) and not isinstance(target, (ClassRefT, FuncT))

    def mismatch(self, node, target: T, src: T, what: str) -> None:
        if isinstance(target, NumT) and isinstance(src, NumT):
            if target.dims != src.dims:
                self.err(node, "UnitError",
                         f"{what}: expected {target.describe()}, got {src.describe()}",
                         "dimensions must match; Pulse converts between units of the same dimension automatically")
            else:
                self.err(node, "NominalTypeError",
                         f"{what}: expected {target}, got {src}",
                         f"{src} and {target} share a unit but are different clinical quantities")
            return
        if isinstance(target, InstT) and isinstance(src, InstT) and target.cls == src.cls:
            if target.deid and not src.deid:
                self.err(node, "PHILeak", f"{what}: expected {target}, got raw {src} containing PHI",
                         "call .deidentify() first")
                return
        self.err(node, "TypeError", f"{what}: expected {target}, got {src}")

    def phi_type(self, t: T) -> bool:
        """Does a value of this type structurally carry PHI?"""
        if isinstance(t, InstT) and not t.deid:
            ci = self.syms.classes.get(t.cls)
            return bool(ci and ci.has_phi)
        if isinstance(t, ListT):
            return self.phi_type(t.elem)
        if isinstance(t, MapT):
            return self.phi_type(t.value)
        return False

    # ---- scopes -------------------------------------------------------------
    def push(self) -> None:
        self.scopes.append({})

    def pop(self) -> None:
        self.scopes.pop()

    def declare(self, node, name: str, t: T, taint: bool) -> None:
        if name in self.scopes[-1]:
            self.err(node, "NameError", f"'{name}' is already declared in this scope")
        decl = (getattr(node, "file", None), getattr(node, "line", 0), getattr(node, "col", 0), name)
        self.scopes[-1][name] = Var(t, taint, decl=decl)
        self.syms.local_decls.append(decl)
        self.syms.decls.append((name, t, getattr(node, "line", 0), getattr(node, "file", None)))
        if taint:
            self.syms.tainted.add((name, getattr(node, "line", 0), getattr(node, "file", None)))

    def lookup(self, name: str, node=None) -> Var | None:
        v = None
        for s in reversed(self.scopes):
            if name in s:
                v = s[name]
                break
        if v is None:
            v = getattr(self, "global_consts", {}).get(name)
        if v is not None and node is not None and v.decl is not None:
            node.ref_decl = v.decl          # what this name refers to (go to definition, rename)
        return v

    # ---- bodies -------------------------------------------------------------
    def check_method(self, mi: MethodInfo, self_type: T | None, in_agent: bool = False) -> None:
        if (mi.returns_taint is not None or id(mi) in self.in_progress) and not in_agent:
            return
        # Recursion: assume the result is clean, analyse, and analyse again if that assumption
        # turned out wrong (taint only grows, so two passes reach the answer).
        self.in_progress.add(id(mi))
        self.analysis_stack.append(mi)
        mi.returns_taint = False
        mark = len(self.diags)
        result = self.analyze(mi, self_type, [False] * len(mi.params), in_agent)
        if result:
            del self.diags[mark:]
            for dep in self.dependents.pop(id(mi), []):   # they assumed this was clean
                dep.returns_taint = None
            mi.returns_taint = True
            result = self.analyze(mi, self_type, [False] * len(mi.params), in_agent)
        mi.returns_taint = result
        self.analysis_stack.pop()
        self.in_progress.discard(id(mi))

    def analyze(self, mi: MethodInfo, self_type: T | None, taints: list, in_agent: bool = False) -> bool:
        """Verify one action body; returns whether its result can carry PHI."""
        saved_scopes, saved_ctx = self.scopes, self.ctx
        self.scopes = [{}]
        self.ctx = Ctx(ret=mi.ret, fn_name=mi.name, self_type=self_type, in_agent=in_agent)
        self.ctx.generated = getattr(mi.decl, "generated", False)
        for (pname, ptype), p in zip(mi.params, mi.decl.params):
            if p.default is not None:
                dt, dtaint = self.expr(p.default)
                if not self.assignable(ptype, dt):
                    self.mismatch(p.default, ptype, dt, f"default of '{pname}'")
                if dtaint:
                    self.err(p.default, "PHILeak", "a default value cannot contain confidential data")
        for (pname, ptype), p, t in zip(mi.params, mi.decl.params, taints):
            if in_agent and self.phi_type(ptype):
                self.err(p.type, "PHILeak",
                         f"agent action '{mi.name}' accepts raw {ptype}, which contains confidential fields",
                         f"declare the parameter as Deidentified<{ptype}>; agents may only see de-identified data")
            self.declare(p, pname, ptype, t or self.phi_type(ptype))
        decl = mi.decl
        if (decl.requires or decl.ensures) and in_agent:
            self.err((decl.requires or decl.ensures)[0], "SafetyCage",
                     f"agent action '{mi.name}' can't have requires/ensures",
                     "fence an agent's output with a 'constraint' instead")
        for c in decl.requires:
            self.contract(c)
        self.block(mi.decl.body)
        if not isinstance(mi.ret, NoneT) and not self.always_returns(mi.decl.body):
            self.err(mi.decl, "TypeError", f"action '{mi.name}' must return {mi.ret} on every path")
        if decl.ensures:
            self.push()
            if "result" in [pn for pn, _ in mi.params]:
                self.err(decl.ensures[0], "NameError", "a function with 'ensures' can't have a parameter called 'result'",
                         "'result' is the value the function returns")
            elif not isinstance(mi.ret, NoneT):
                self.declare(decl.ensures[0], "result", mi.ret, self.ctx.returned_taint)
            saved_pc = self.ctx.pc_taint
            for c in decl.ensures:
                self.contract(c)
            self.ctx.pc_taint = saved_pc
            self.pop()
        result = self.ctx.returned_taint
        self.scopes, self.ctx = saved_scopes, saved_ctx
        return result

    def json_ok(self, t, returning: bool = False) -> bool:
        if isinstance(t, (NumT, TextT, BoolT, AnyT, InstT)):
            return True
        if isinstance(t, ListT):
            return self.json_ok(t.elem, returning)
        if isinstance(t, MapT):
            return self.json_ok(t.value, returning)
        if returning and isinstance(t, NoneT):
            return True
        if returning and isinstance(t, ProposalT):
            return self.json_ok(t.inner, True)
        return False

    def check_api(self, mi: MethodInfo) -> None:
        """'api function': inputs come from JSON, the result goes back as JSON."""
        for (pname, ptype), p in zip(mi.params, mi.decl.params):
            if not self.json_ok(ptype):
                self.err(p.type, "TypeError", f"api parameter '{pname}' cannot be read from JSON: {ptype}")
        if not self.json_ok(mi.ret, returning=True):
            self.err(mi.decl, "TypeError", f"api function '{mi.name}' cannot send {mi.ret} as JSON")
        if (mi.returns_taint or self.phi_type(mi.ret)) and not mi.decl.api_roles:
            self.err(mi.decl, "PHILeak", f"api function '{mi.name}' returns confidential data to anyone who calls it",
                     f'only signed-in staff may receive it: add the roles, e.g. "api function {mi.name}(...): ... for \"Doctor\", \"Nurse\""')
        asks = []

        def walk(n):
            if isinstance(n, A.Call) and isinstance(n.func, A.Name) and n.func.name in ("form", "confirm", "choose", "pick"):
                asks.append(n)
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
        walk(mi.decl.body)
        for n in asks:
            self.err(n, "TypeError", f"api function '{mi.name}' cannot ask a person with {n.func.name}()",
                     "an API call has no screen; take the answer as a parameter instead")

    def event_type(self, event: str):
        hs = self.syms.handlers.get(event)
        return self.resolve(hs[0].params[0].type) if hs else None

    def check_handler(self, h, first) -> None:
        saved_scopes, saved_ctx = self.scopes, self.ctx
        self.scopes = [{}]
        self.ctx = Ctx(ret=NONE, fn_name=f"on {h.event}")
        vt = self.resolve(h.params[0].type)
        if h is not first and not self.assignable(self.resolve(first.params[0].type), vt):
            self.err(h.params[0].type, "TypeError",
                     f"every 'on {h.event}' handler must take the same type as the first ({first.params[0].type})")
        self.declare(h.params[0], h.params[0].name, vt, self.phi_type(vt))
        if len(h.params) == 2:
            bt = self.resolve(h.params[1].type)
            if not (isinstance(bt, ListT) and self.assignable(bt.elem, vt) and self.assignable(vt, bt.elem)):
                self.err(h.params[1].type, "TypeError", f"the second parameter holds the earlier values: List<{vt}>")
            self.declare(h.params[1], h.params[1].name, bt, self.phi_type(bt))
        if h.cond is not None:
            ct, ctaint = self.expr(h.cond)
            if not isinstance(ct, (BoolT, AnyT)):
                self.err(h.cond, "TypeError", f"'when' needs a Bool, got {ct}")
            self.ctx.pc_taint = ctaint
        self.block(h.body)
        self.scopes, self.ctx = saved_scopes, saved_ctx

    def s_Emit(self, s) -> None:
        t, _ = self.expr(s.expr)
        if self.ctx.in_agent or self.ctx.in_constraint:
            self.err(s, "SafetyCage", "agents cannot emit events", "agents propose; the program reacts")
        et = self.event_type(s.event)
        if et is None:
            self.err(s, "NameError", f"no 'on {s.event}(...)' handler for this event",
                     did_you_mean(s.event, self.syms.handlers))
        elif not self.assignable(et, t):
            self.mismatch(s.expr, et, t, f"emit {s.event}")

    def s_OnDecl(self, s) -> None:
        self.err(s, "SyntaxError", "event handlers are declared at the top level")

    def check_agent(self, ag: AgentInfo) -> None:
        for mi in ag.methods.values():
            if isinstance(mi.ret, NoneT):
                self.err(mi.decl, "SafetyCage",
                         f"agent action '{mi.name}' must declare what it proposes (e.g. '-> mg')")
                continue
            self.check_method(mi, AgentT(ag.name), in_agent=True)
            guarded = [c for c in ag.constraints if self.constraint_binding(c, mi) is not None]
            if not guarded:
                self.err(mi.decl, "SafetyCage",
                         f"agent action '{mi.name}' proposes {mi.ret} but no constraint guards {mi.ret} outputs",
                         f"add e.g. 'constraint max_{mi.name}(x: {mi.ret}) {{ require ... else \"...\" }}'")
        for c in ag.constraints:
            saved_scopes, saved_ctx = self.scopes, self.ctx
            self.scopes = [{}]
            self.ctx = Ctx(ret=None, fn_name=c.name, in_constraint=True, dose_type=c.type)
            self.ctx.ret = NONE
            self.declare(c.decl.param, c.param, c.type, False)
            for (pname, ptype), p in zip(c.context, c.decl.context):
                if self.phi_type(ptype):
                    self.err(p.type, "PHILeak", f"constraint '{c.name}' takes raw {ptype}",
                             f"use Deidentified<{ptype}>, as the agent action does")
                self.declare(p, pname, ptype, False)
            if c.context and not any(self.constraint_binding(c, mi) is not None for mi in ag.methods.values()):
                self.warn(c.decl, "SafetyCage",
                          f"constraint '{c.name}' matches no agent action: its extra parameters must match the action's inputs")
            has_require = False
            for s in c.decl.body:
                if isinstance(s, A.Require):
                    has_require = True
                if isinstance(s, A.Return):
                    self.err(s, "SafetyCage", "constraints cannot return; use 'require <condition> else \"reason\"'")
                    continue
                self.stmt(s)
            if not has_require:
                self.err(c.decl, "SafetyCage", f"constraint '{c.name}' has no 'require' rule")
            self.scopes, self.ctx = saved_scopes, saved_ctx

    def check_reviews(self, ag: AgentInfo) -> None:
        for r in ag.reviews:
            saved_scopes, saved_ctx = self.scopes, self.ctx
            self.scopes = [{}]
            self.ctx = Ctx(ret=NONE, fn_name=r.name, in_agent=True, in_review=True, self_type=AgentT(ag.name))
            self.declare(r.decl.param, r.param, r.type, False)
            for (pname, ptype), p in zip(r.context, r.decl.context):
                if self.phi_type(ptype):
                    self.err(p.type, "PHILeak", f"review '{r.name}' takes raw {ptype}",
                             f"use Deidentified<{ptype}>; specialists only see de-identified data")
                self.declare(p, pname, ptype, False)
            has_object = False

            def walk(stmts):
                nonlocal has_object
                for s in stmts:
                    if isinstance(s, A.Object):
                        has_object = True
                    for sub in ("then", "els", "body", "handler", "final"):
                        if isinstance(getattr(s, sub, None), list):
                            walk(getattr(s, sub))
            walk(r.decl.body)
            for s in r.decl.body:
                if isinstance(s, A.Return):
                    self.err(s, "SafetyCage", "reviews cannot return; use 'object \"reason\"' to object")
                    continue
                self.stmt(s)
            if not has_object:
                self.err(r.decl, "SafetyCage", f"review '{r.name}' never objects",
                         "a review should say when it disagrees: 'if ... { object \"reason\" }'")
            self.scopes, self.ctx = saved_scopes, saved_ctx

    def s_Object(self, s: A.Object) -> None:
        if not self.ctx.in_review:
            self.err(s, "SyntaxError", "'object' can only be used inside an agent's review")
        mt, mtaint = self.expr(s.message)
        if not isinstance(mt, (TextT, AnyT)):
            self.err(s.message, "TypeError", f"an objection must be Text, got {mt}")
        if mtaint:
            self.err(s.message, "PHILeak", "objection contains confidential data")

    def constraint_binding(self, c: ConstraintInfo, mi: MethodInfo) -> dict | None:
        """Which agent-action inputs a constraint's extra parameters bind to, or None if it doesn't apply.

        The first constraint parameter is the proposed value. Each extra parameter binds to the
        first action parameter of a compatible type, so a constraint can check e.g. a fluid volume
        against the patient's weight.
        """
        if not self.assignable(c.type, mi.ret):
            return None
        binding = {}
        used = set()
        for name, t in c.context:
            match = next((pn for pn, pt in mi.params if pn not in used and self.assignable(t, pt)), None)
            if match is None:
                return None
            binding[name] = match
            used.add(match)
        return binding

    def always_returns(self, body: list) -> bool:
        for s in body:
            if isinstance(s, A.Return):
                return True
            if isinstance(s, A.If) and s.els is not None:
                if self.always_returns(s.then) and self.always_returns(s.els):
                    return True
            if isinstance(s, A.Try):
                if s.final is not None and self.always_returns(s.final):
                    return True
                if self.always_returns(s.body) and (s.handler is None or self.always_returns(s.handler)):
                    return True
            if isinstance(s, A.Throw):
                return True
            if isinstance(s, A.Switch) and (s.default is not None or getattr(s, "exhaustive", False)):
                bodies = [b for _, b in s.cases] + ([s.default] if s.default is not None else [])
                if all(self.always_returns(b) for b in bodies):
                    return True
        return False

    def block(self, stmts: list) -> None:
        for s in stmts:
            self.stmt(s)

    # ---- statements -----------------------------------------------------------
    def stmt(self, s) -> None:
        m = getattr(self, "s_" + type(s).__name__, None)
        if m is None:
            self.err(s, "SyntaxError", f"'{type(s).__name__}' is only allowed at the top level")
            return
        m(s)

    def s_Let(self, s: A.Let) -> None:
        self._let(s)
        if s.const:
            v = self.lookup(s.name)
            if v is not None:
                v.const = True

    def _let(self, s: A.Let) -> None:
        t, taint = self.expr(s.expr)
        if isinstance(t, NoneT):
            self.err(s.expr, "TypeError", "cannot bind a value of type None")
        if s.type is not None:
            decl = self.resolve(s.type)
            if not self.assignable(decl, t):
                self.mismatch(s.expr, decl, t, f"'{s.name}'")
            elif isinstance(decl, NumT) and isinstance(t, NumT) and decl.tag is None and t.tag:
                decl = NumT(decl.dims, decl.units, t.tag)
            t = decl
        elif isinstance(t, ListT) and isinstance(t.elem, AnyT) and isinstance(s.expr, A.ListLit):
            self.err(s, "TypeError", f"cannot infer the type of empty list '{s.name}'",
                     f"annotate it, e.g. 'let {s.name}: List<Text> = []'")
        elif isinstance(t, MapT) and isinstance(t.key, AnyT) and isinstance(s.expr, A.MapLit):
            self.err(s, "TypeError", f"cannot infer the type of empty map '{s.name}'",
                     f"annotate it, e.g. 'let {s.name}: Map<Text, mg> = {{}}'")
        self.declare(s, s.name, t, taint or self.ctx.pc_taint)
        if taint and self.raw_reads(s.expr):
            self.scopes[-1][s.name].raw = True

    def s_Assign(self, s: A.Assign) -> None:
        t, taint = self.expr(s.expr)
        taint = taint or self.ctx.pc_taint
        if isinstance(s.target, A.Name):
            v = self.lookup(s.target.name, s.target)
            if v is None:
                self.err(s.target, "NameError", f"'{s.target.name}' is not declared; use 'let'",
                         did_you_mean(s.target.name, self.visible_names()))
                return
            if v.const:
                self.err(s.target, "ConstError", f"'{s.target.name}' is a constant and cannot be changed")
                return
            if not self.assignable(v.type, t):
                self.mismatch(s.expr, v.type, t, f"assignment to '{s.target.name}'")
            v.taint = v.taint or taint
            return
        if isinstance(s.target, A.Index):
            self.assign_index(s.target, t, taint, s.expr)
            return
        obj_t, _ = self.expr(s.target.obj)
        if isinstance(obj_t, AnyT):
            return
        if not isinstance(obj_t, InstT):
            self.err(s.target, "TypeError", f"cannot assign to a member of {obj_t}")
            return
        fi = self.syms.classes[obj_t.cls].fields.get(s.target.name)
        if fi is not None and fi.decl.private and not self.inside_class(obj_t.cls):
            self.err(s.target, "PrivateAccess", f"'{s.target.name}' is private to {obj_t.cls}",
                     "change it through one of the class's functions")
            return
        if fi is None:
            self.err(s.target, "NameError", f"{obj_t.cls} has no field '{s.target.name}'",
                     did_you_mean(s.target.name, self.syms.classes[obj_t.cls].fields))
            return
        if obj_t.deid and fi.confidential:
            self.err(s.target, "PHILeak", f"'{s.target.name}' was removed by deidentify() and cannot be set")
            return
        machine = self.syms.classes[obj_t.cls].decl.machine
        if machine is not None and fi.name in ("state", "history") and not getattr(self.ctx, "generated", False):
            self.err(s.target, "MachineError", f"the {fi.name} of machine {obj_t.cls} only changes through its events",
                     "call an event, e.g. " + (f"{machine.events[0].name}()" if machine.events else "an event"))
            return
        if self.class_invariants(obj_t.cls) and not self.inside_class(obj_t.cls):
            s.check_invariant = True
        if not self.assignable(fi.type, t):
            self.mismatch(s.expr, fi.type, t, f"field '{obj_t.cls}.{fi.name}'")
        if taint and not fi.confidential:
            self.err(s.expr, "PHILeak",
                     f"confidential data assigned to non-confidential field '{obj_t.cls}.{fi.name}'",
                     "this would launder PHI; mark the field 'confidential' or pseudonymize() the value")

    def assign_index(self, target: A.Index, t: T, taint: bool, value_node) -> None:
        ct, _ = self.expr(target.obj)
        kt, ktaint = self.expr(target.index)
        if isinstance(ct, MapT):
            if not self.assignable(ct.key, kt):
                self.mismatch(target.index, ct.key, kt, "map key")
            if not self.assignable(ct.value, t):
                self.mismatch(value_node, ct.value, t, "map value")
        elif isinstance(ct, ListT):
            if not (isinstance(kt, AnyT) or (isinstance(kt, NumT) and not kt.dims)):
                self.err(target.index, "TypeError", f"list index must be a Number, got {kt}")
            if not self.assignable(ct.elem, t):
                self.mismatch(value_node, ct.elem, t, "list element")
        elif not isinstance(ct, AnyT):
            self.err(target, "TypeError", f"cannot assign into {ct}")
            return
        if (taint or ktaint) and isinstance(target.obj, A.Name):
            v = self.lookup(target.obj.name)
            if v:
                v.taint = True

    def s_While(self, s: A.While) -> None:
        ct, ctaint = self.expr(s.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(s.cond, "TypeError", f"while condition must be Bool, got {ct}")
        saved = self.ctx.pc_taint
        self.ctx.pc_taint = saved or ctaint
        self.ctx.loop_depth += 1
        for silent in (True, False):   # first pass lets loop-carried taint reach earlier lines
            mark = len(self.diags)
            self.push()
            self.block(s.body)
            self.pop()
            if silent:
                del self.diags[mark:]
        self.ctx.loop_depth -= 1
        self.ctx.pc_taint = saved

    def s_Break(self, s) -> None:
        if self.ctx.loop_depth == 0:
            self.err(s, "SyntaxError", "'break' outside of a loop")

    def s_Continue(self, s) -> None:
        if self.ctx.loop_depth == 0:
            self.err(s, "SyntaxError", "'continue' outside of a loop")

    def s_If(self, s: A.If) -> None:
        ct, ctaint = self.expr(s.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(s.cond, "TypeError", f"condition must be Bool, got {ct}")
        saved = self.ctx.pc_taint
        self.ctx.pc_taint = saved or ctaint
        self.push()
        self.block(s.then)
        self.pop()
        if s.els is not None:
            self.push()
            self.block(s.els)
            self.pop()
        self.ctx.pc_taint = saved

    def s_For(self, s: A.For) -> None:
        it, taint = self.expr(s.iter)
        elem: T = ANY
        if isinstance(it, ListT):
            elem = it.elem
        elif isinstance(it, MapT):
            elem = it.key
        elif isinstance(it, (SetT, QueueT)):
            elem = it.elem
        elif not isinstance(it, AnyT):
            self.err(s.iter, "TypeError", f"can only loop over a List or Map, got {it}")
        value_t: T | None = None
        if s.value_var is not None:
            if isinstance(it, MapT):
                value_t = it.value
            elif not isinstance(it, AnyT):
                self.err(s, "TypeError", f"'key => value' needs a Map, got {it}",
                         "for a list write: foreach (list as item) { ... }")
            value_t = value_t or ANY
        self.ctx.loop_depth += 1
        for silent in (True, False):
            mark = len(self.diags)
            self.push()
            self.declare(s, s.var, elem, taint or self.phi_type(elem))
            if value_t is not None:
                self.declare(s, s.value_var, value_t, taint or self.phi_type(value_t))
            self.block(s.body)
            self.pop()
            if silent:
                del self.diags[mark:]
        self.ctx.loop_depth -= 1

    def s_ForC(self, s: A.ForC) -> None:
        self.push()
        if s.init is not None:
            self.stmt(s.init)
        ctaint = False
        if s.cond is not None:
            ct, ctaint = self.expr(s.cond)
            if not isinstance(ct, (BoolT, AnyT)):
                self.err(s.cond, "TypeError", f"for condition must be Bool, got {ct}")
        saved = self.ctx.pc_taint
        self.ctx.pc_taint = saved or ctaint
        self.ctx.loop_depth += 1
        for silent in (True, False):
            mark = len(self.diags)
            self.push()
            self.block(s.body)
            self.pop()
            if s.update is not None:
                self.stmt(s.update)
            if silent:
                del self.diags[mark:]
        self.ctx.loop_depth -= 1
        self.ctx.pc_taint = saved
        self.pop()

    def s_Throw(self, s: A.Throw) -> None:
        t, taint = self.expr(s.expr)
        if not isinstance(t, (TextT, AnyT)):
            self.err(s.expr, "TypeError", f"throw needs a Text message, got {t}",
                     'e.g. throw "weight is missing";')
        if taint:
            self.err(s.expr, "PHILeak", "error message contains confidential data")

    def s_Try(self, s: A.Try) -> None:
        self.push()
        self.block(s.body)
        self.pop()
        if s.handler is not None:
            self.push()
            if s.var is not None:
                self.declare(s, s.var, TEXT, False)
            self.block(s.handler)
            self.pop()
        if s.final is not None:
            self.push()
            self.block(s.final)
            self.pop()

    def s_ActionDecl(self, s) -> None:
        self.err(s, "SyntaxError", "functions are declared at the top level, not inside a block")

    def s_Return(self, s: A.Return) -> None:
        if self.ctx.ret is None:
            self.err(s, "SyntaxError", "'return' outside of an action")
            return
        if s.expr is None:
            if not isinstance(self.ctx.ret, NoneT):
                self.err(s, "TypeError", f"action '{self.ctx.fn_name}' must return {self.ctx.ret}")
            return
        t, taint = self.expr(s.expr)
        if isinstance(self.ctx.ret, NoneT):
            self.err(s.expr, "TypeError",
                     f"action '{self.ctx.fn_name}' has no return type but returns {t}",
                     f"declare it: 'action {self.ctx.fn_name}(...) -> {t}'")
        elif not self.assignable(self.ctx.ret, t):
            self.mismatch(s.expr, self.ctx.ret, t, f"return value of '{self.ctx.fn_name}'")
        self.ctx.returned_taint = self.ctx.returned_taint or taint or self.ctx.pc_taint
        if self.ctx.in_agent:
            if taint:
                self.err(s.expr, "PHILeak", "agent output depends on confidential data")
            if s.because is None:
                self.err(s, "Explainability",
                         f"agent action '{self.ctx.fn_name}' returns a bare decision",
                         "every agent output needs a reasoning trace: 'return x because \"...\"'")
        if s.because is not None:
            bt, btaint = self.expr(s.because)
            if not isinstance(bt, (TextT, AnyT)):
                self.err(s.because, "TypeError", f"reasoning trace must be Text, got {bt}")
            if btaint:
                self.err(s.because, "PHILeak", "reasoning trace contains confidential data")
            if not self.ctx.in_agent:
                self.warn(s, "Explainability", "'because' is only recorded for agent actions")

    def s_Require(self, s: A.Require) -> None:
        ct, _ = self.expr(s.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(s.cond, "TypeError", f"require condition must be Bool, got {ct}")
        mt, mtaint = self.expr(s.message)
        if not isinstance(mt, (TextT, AnyT)):
            self.err(s.message, "TypeError", f"require message must be Text, got {mt}")
        if mtaint:
            self.err(s.message, "PHILeak", "require message contains confidential data")

    # ---- v2.7: contracts, invariants, state machines, retry, match -----------------------
    def contract(self, c: A.Contract) -> None:
        ct, _ = self.expr(c.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(c.cond, "TypeError", f"'{c.kind}' needs a Bool condition, got {ct}")
        if c.message is not None:
            mt, mtaint = self.expr(c.message)
            if not isinstance(mt, (TextT, AnyT)):
                self.err(c.message, "TypeError", f"'{c.kind}' message must be Text, got {mt}")
            if mtaint:
                self.err(c.message, "PHILeak", f"'{c.kind}' message contains confidential data")

    def check_invariants(self, ci: ClassInfo) -> None:
        if not ci.decl.invariants:
            return
        saved_scopes, saved_ctx = self.scopes, self.ctx
        self.scopes = [{}]
        self.ctx = Ctx(fn_name=f"{ci.name} invariant", self_type=InstT(ci.name))
        for c in ci.decl.invariants:
            self.contract(c)
        self.scopes, self.ctx = saved_scopes, saved_ctx

    def class_invariants(self, cls: str) -> list:
        """Every invariant an object of this class must keep: its own and its parents'."""
        out, ci, seen = [], self.syms.classes.get(cls), set()
        while ci is not None and ci.name not in seen:
            seen.add(ci.name)
            out = list(ci.decl.invariants) + out
            ci = self.syms.classes.get(ci.parent) if ci.parent else None
        return out

    def static_contracts(self, call: A.Call, mi: MethodInfo, what: str) -> None:
        """A call whose arguments are written as numbers is checked against the function's
        'requires' before the program runs, like a literal 'limit'."""
        if not mi.decl.requires:
            return
        env = dict(getattr(self, "global_const_values", {}))
        for (pname, _), a in zip(mi.params, call.args):
            env[pname] = self.const_value(a)
        for k, a in call.kwargs.items():
            env[k] = self.const_value(a)
        for (pname, _), p in zip(mi.params, mi.decl.params):
            if pname not in env and p.default is not None:
                env[pname] = self.const_value(p.default)
        for c in mi.decl.requires:
            try:
                ok = _const_eval(c.cond, env)
            except Exception:   # noqa: BLE001 - anything unusual: leave it to run time
                ok = None
            if ok is False:
                shown = ", ".join(str(env[pn]) if env.get(pn) is not None else "..." for pn, _ in mi.params)
                why = f" ({c.message.value})" if isinstance(c.message, A.Str) else ""
                self.err(call, "ContractViolation", f"{what} is called with ({shown}), which breaks 'requires {c.text}'{why}",
                         "the function promises to work only when its 'requires' conditions hold")
                return

    def s_Fail(self, s: A.Fail) -> None:
        mt, mtaint = self.expr(s.message)
        if mtaint:
            self.err(s.message, "PHILeak", "error message contains confidential data")

    def s_UnitDecl(self, s) -> None:
        self.err(s, "SyntaxError", "units are declared at the top level")

    def s_Retry(self, s: A.Retry) -> None:
        nt, _ = self.expr(s.times)
        if not (isinstance(nt, AnyT) or isinstance(nt, NumT) and not nt.dims):
            self.err(s.times, "TypeError", f"retry needs a number of times, got {nt}")
        q = self.const_value(s.times)
        if q is not None and (q.value < 1 or q.value != int(q.value)):
            self.err(s.times, "TypeError", "retry needs a whole number of times, at least 1")
        if s.every is not None:
            et, _ = self.expr(s.every)
            if not isinstance(et, AnyT) and not (isinstance(et, NumT) and et.dims == dims_of({"s": 1})):
                self.err(s.every, "UnitError", f"'every' needs a time, e.g. every 30 s; got {et}")
        if s.backoff is not None:
            bt, _ = self.expr(s.backoff)
            if not (isinstance(bt, AnyT) or isinstance(bt, NumT) and not bt.dims):
                self.err(s.backoff, "TypeError", f"'backoff' multiplies the wait by a plain number, got {bt}")

        def walk(stmts, depth):
            for st in stmts or []:
                if isinstance(st, (A.Break, A.Continue)) and depth == 0:
                    self.err(st, "SyntaxError", f"'{'break' if isinstance(st, A.Break) else 'continue'}' can't leave a retry block",
                             "set a variable and test it after the retry")
                elif isinstance(st, (A.While, A.For, A.ForC)):
                    walk(st.body, depth + 1)
                elif isinstance(st, A.If):
                    walk(st.then, depth)
                    walk(st.els, depth)
                elif isinstance(st, A.Try):
                    walk(st.body, depth)
                    walk(st.handler, depth)
                    walk(st.final, depth)
                elif isinstance(st, A.Switch):
                    for _, b in st.cases:
                        walk(b, depth)
                    walk(st.default, depth)
                elif isinstance(st, A.Retry):
                    walk(st.body, depth)
                    walk(st.fallback, depth)
        walk(s.body, 0)
        self.push()
        self.block(s.body)
        self.pop()
        if s.fallback is not None:
            self.push()
            if s.var is not None:
                self.declare(s, s.var, TEXT, False)
            self.block(s.fallback)
            self.pop()

    def e_Match(self, e: A.Match):
        st, staint = self.expr(e.subject)
        numeric = isinstance(st, NumT)
        rtype, taint = None, staint
        bands = []           # (lo, lo_closed, hi, hi_closed, pattern) in SI units
        all_const = True
        seen = {}
        has_ranges = False

        def num_operand(node, what):
            t, tt = self.expr(node)
            if isinstance(t, AnyT) or isinstance(st, AnyT):
                return None, tt
            if not isinstance(t, NumT) or not numeric:
                self.err(node, "TypeError", f"a {what} needs numbers, but the match is on {st}" if not numeric
                         else f"a {what} needs a number, got {t}")
                return None, tt
            if t.dims != st.dims:
                self.err(node, "UnitError", f"{t} can't be compared with {st} ({dim_name(t.dims)} vs {dim_name(st.dims)})")
                return None, tt
            q = self.const_value(node) if not isinstance(node, A.Name) else self.named_const(node)
            return (q.si() if q is not None else None), tt

        for arm in e.arms:
            for p in arm.patterns:
                if p.kind == "value":
                    v = p.value
                    if isinstance(st, EnumT) and isinstance(v, A.Name) and v.name in st.values and self.lookup(v.name) is None:
                        v.enum_value = (st.name, v.name)
                        key = v.name
                    else:
                        vt, vtaint = self.expr(v)
                        taint = taint or vtaint
                        if isinstance(vt, ClassRefT) or not (self.assignable(st, vt) or self.assignable(vt, st)):
                            self.err(v, "TypeError", f"{vt} can't match a value of type {st}")
                            continue
                        key = None
                        if isinstance(st, EnumT) and isinstance(v, A.Member):
                            key = v.name
                        elif isinstance(v, A.Str):
                            key = repr(v.value)
                        elif isinstance(v, A.Bool):
                            key = str(v.value).lower()
                        if numeric:
                            q = self.named_const(v) if isinstance(v, A.Name) else self.const_value(v)
                            if q is None:
                                all_const = False
                            else:
                                bands.append((q.si(), True, q.si(), True, p))
                    if key is not None:
                        if key in seen:
                            self.err(p, "BandOverlap", f"{key.strip(chr(39))} is matched twice in this match")
                        seen[key] = p
                    continue
                has_ranges = True
                if p.kind == "range":
                    lo, t1 = num_operand(p.lo, "range")
                    hi, t2 = num_operand(p.hi, "range")
                    taint = taint or t1 or t2
                    if lo is None or hi is None:
                        all_const = False
                        continue
                    if lo > hi or (lo == hi and p.open_hi):
                        self.err(p, "TypeError", "this range is empty: its start is above its end")
                        continue
                    bands.append((lo, True, hi, not p.open_hi, p))
                else:
                    v, t1 = num_operand(p.value, "comparison")
                    taint = taint or t1
                    if v is None:
                        all_const = False
                        continue
                    inf = float("inf")
                    bands.append({"<": (-inf, False, v, False, p), "<=": (-inf, False, v, True, p),
                                  ">": (v, False, inf, False, p), ">=": (v, True, inf, False, p)}[p.op])
            saved = self.ctx.pc_taint
            self.ctx.pc_taint = saved or staint
            bt, btaint = self.expr(arm.body)
            self.ctx.pc_taint = saved
            taint = taint or btaint
            rtype = self.unify(rtype, bt, arm.body)
        if e.default is not None:
            saved = self.ctx.pc_taint
            self.ctx.pc_taint = saved or staint
            bt, btaint = self.expr(e.default)
            self.ctx.pc_taint = saved
            taint = taint or btaint
            rtype = self.unify(rtype, bt, e.default)
        if isinstance(st, AnyT):
            return rtype or ANY, taint
        if numeric and (bands or not all_const):
            self.check_bands(e, st, bands, all_const)
        elif has_ranges is False and e.default is None:
            if isinstance(st, EnumT):
                missing = [v for v in st.values if v not in seen]
                e.exhaustive = not missing
                if missing:
                    self.err(e, "MissingCase", f"match on {st.name} has no arm for {', '.join(missing)}",
                             "add the missing values, or an 'else -> ...' arm: a forgotten case is a silent clinical gap")
            elif isinstance(st, BoolT):
                missing = [v for v in ("true", "false") if v not in seen]
                if missing:
                    self.err(e, "MissingCase", f"match on a Bool has no arm for {missing[0]}")
            else:
                self.err(e, "MissingCase", f"a match on {st} needs an 'else -> ...' arm",
                         "only numbers with fixed bands, enums and Bool can be proved complete")
        return rtype or ANY, taint

    def named_const(self, node):
        """The value of a top-level 'const' written as a number, e.g. const LOW = 9 bpm."""
        if any(node.name in sc for sc in self.scopes):
            return None
        return getattr(self, "global_const_values", {}).get(node.name)

    def unify(self, rtype, bt, node):
        if rtype is None or isinstance(rtype, AnyT):
            return bt
        if self.assignable(rtype, bt):
            return rtype
        if self.assignable(bt, rtype):
            return bt
        self.err(node, "TypeError", f"every arm of a match must give the same type: {rtype} and {bt}")
        return rtype

    def check_bands(self, e: A.Match, st, bands: list, all_const: bool) -> None:
        """Prove that number bands neither overlap nor leave gaps (v2.7)."""
        scale = 1.0
        if st.units:
            from .units import scale_of
            scale = scale_of(st.units)
        unit = format_units(st.units) if st.units else ""

        def show(x):
            from .units import _fmt_num
            v = _fmt_num(round(x / scale, 10))
            return f"{v} {unit}".rstrip()

        def band(b):
            lo, lc, hi, hc, _ = b
            if lo == hi:
                return show(lo)
            if lo == float("-inf"):
                return ("<= " if hc else "< ") + show(hi)
            if hi == float("inf"):
                return (">= " if lc else "> ") + show(lo)
            return f"{show(lo)} {'..' if hc else '..<'} {show(hi)}"

        order = sorted(bands, key=lambda b: (b[0], not b[1]))
        for a, b in zip(order, order[1:]):
            if a[2] > b[0] or (a[2] == b[0] and a[3] and b[1]):
                at = b[0] if a[2] >= b[0] else a[2]
                both = max(a[0], b[0])
                self.err(b[4], "BandOverlap", f"{band(b)} overlaps {band(a)}: both match {show(both)}",
                         "each value must belong to exactly one band; end one band where the next starts, "
                         "e.g. 9 ..< 12 then 12 .. 20")
                return
        if e.default is not None:
            return
        if not all_const:
            self.err(e, "MissingCase", "Pulse can't prove this match covers every value: some limits are not fixed numbers",
                     "write the limits as numbers or consts, or add an 'else -> ...' arm")
            return
        inf = float("inf")
        dlo, dhi, dlc, dhc = -inf, inf, False, False
        dom = self.limit_domain(e.subject)
        if dom is not None:
            dlo, dhi = dom
            dlc = dhc = True
        cur, need = dlo, dlc
        for lo, lc, hi, hc, _ in order:
            if hi < cur or (hi == cur and not hc and not need):
                continue
            if lo > cur or (lo == cur and need and not lc):
                self.gap(e, cur, need, lo, lc, show, dom is not None)
                return
            if hi > cur:
                cur, need = hi, not hc
            elif hi == cur and hc:
                need = False
            if cur >= dhi and not (cur == dhi and need and dhc):
                return
        if cur < dhi or (cur == dhi and need and dhc):
            self.gap(e, cur, need, dhi, False, show, dom is not None)

    def gap(self, e, a, a_open_needed, b, b_closed, show, limited):
        inf = float("inf")
        if a == -inf:
            what = f"values below {show(b)}" if b_closed else f"values up to {show(b)}"
        elif b == inf:
            what = f"{show(a)} and above" if a_open_needed else f"values above {show(a)}"
        elif a == b:
            what = show(a)
        else:
            lo = f"from {show(a)}" if a_open_needed else f"above {show(a)}"
            hi = f"below {show(b)}" if b_closed else f"up to {show(b)}"
            mid = show((a + b) / 2)
            what = f"values {lo} and {hi} (for example {mid})"
        hint = "close the gap (a band written a ..< b stops just before b, so the next band can start at b), " \
               "or add an 'else -> ...' arm"
        self.err(e, "MissingCase", f"this match does not cover {what}", hint)

    def limit_domain(self, subject):
        """A field with a constant 'limit' only ever holds values inside it."""
        if not isinstance(subject, A.Member):
            return None
        fd = getattr(subject, "ref_node", None)
        if not isinstance(fd, A.FieldDecl) or fd.limit_lo is None:
            return None
        lo, hi = self.const_value(fd.limit_lo), self.const_value(fd.limit_hi)
        if lo is None or hi is None:
            return None
        return lo.si(), hi.si()

    def s_ExprStmt(self, s: A.ExprStmt) -> None:
        self.expr(s.expr)
        if not isinstance(s.expr, A.Call):
            self.warn(s, "Unused", "expression result is not used")

    # ---- expressions ---------------------------------------------------------
    def expr(self, e) -> tuple[T, bool]:
        t, taint = getattr(self, "e_" + type(e).__name__)(e)
        # a value whose type structurally holds PHI (e.g. a Patient) is always tainted
        return t, taint or self.phi_type(t)

    def e_Num(self, e: A.Num):
        if e.units:
            clash = sorted(u for u in e.units if self.lookup(u) is not None)
            if clash:
                u = clash[0]
                self.err(e, "NameError", f"'{u}' is both a variable and a unit here, and Pulse reads it as the unit",
                         f"rename the variable (e.g. '{u}_value'), or write it in brackets: (500 mL) / {u}")
            return NumT(dims_of(e.units), dict(e.units)), False
        return NUMBER, False

    def e_Str(self, e):
        return TEXT, False

    def e_Bool(self, e):
        return BOOL, False

    def e_NoneLit(self, e):
        return NONE, False

    def e_SuperRef(self, e):
        self.err(e, "SyntaxError", "'super' can only call a method, e.g. super.describe()")
        return ANY, False

    def super_call(self, e: A.Call):
        """super.m(...) / parent::m(...): the parent class's m, run on this object."""
        f = e.func
        st = self.ctx.self_type
        if not isinstance(st, InstT):
            self.err(f.obj, "NameError", "'super' outside of a class method")
            return ANY, False
        ci = self.syms.classes[st.cls]
        if not ci.parent or ci.parent not in self.syms.classes:
            self.err(f.obj, "NameError", f"{st.cls} has no parent class (it doesn't 'inherits' or 'extends' one)")
            return ANY, False
        pci = self.syms.classes[ci.parent]
        mi = pci.methods.get(f.name)
        if mi is not None:
            f.ref_node, e.ref_params = mi.decl, mi.decl.params
        if mi is None:
            self.err(f, "NameError", f"parent class {ci.parent} has no action '{f.name}'",
                     did_you_mean(f.name, list(pci.methods)))
            return ANY, False
        ot = InstT(ci.parent)
        taints = self.check_args(e, mi.params, f"{ci.parent}.{f.name}()", defaults=self.defaults(mi))
        return mi.ret, self.call_taint(e, mi, ot, taints, f"{ci.parent}.{f.name}()")

    def e_SelfRef(self, e):
        if self.ctx.self_type is None:
            self.err(e, "NameError", "'self' outside of a class or agent action")
            return ANY, False
        return self.ctx.self_type, self.phi_type(self.ctx.self_type)

    def e_Name(self, e: A.Name):
        v = self.lookup(e.name, e)
        if v is not None:
            return v.type, v.taint or self.phi_type(v.type)
        if e.name in self.syms.classes:
            return ClassRefT(e.name, "class"), False
        if e.name in self.syms.agents:
            return ClassRefT(e.name, "agent"), False
        if e.name in self.syms.nominals:
            return ClassRefT(e.name, "nominal"), False
        if e.name in self.syms.enums:
            return ClassRefT(e.name, "enum"), False
        if e.name in self.syms.departments:
            e.enum_value = ("Department", e.name)
            return self.syms.enums["Department"], False
        if e.name in ("ICD10", "ICD11", "LOINC", "SNOMED"):
            return ClassRefT(e.name, "code"), False
        if e.name in self.syms.functions:
            return FuncT(e.name), False
        if e.name in CONSTANTS:
            return CONSTANTS[e.name], False
        if e.name in BUILTINS:
            return FuncT(e.name), False
        self.err(e, "NameError", f"'{e.name}' is not defined", did_you_mean(e.name, self.visible_names()))
        return ANY, False

    def e_ListLit(self, e: A.ListLit):
        if not e.items:
            return ListT(ANY), False
        t0, taint = self.expr(e.items[0])
        rest = []
        for it in e.items[1:]:
            t, tt = self.expr(it)
            taint = taint or tt
            rest.append((it, t))
        # mixed objects: use the nearest parent class or protocol they all share
        elem = next((c for c in self.common_types(t0) if all(self.assignable(c, t) for _, t in rest)), t0)
        for it, t in rest:
            if not self.assignable(elem, t):
                self.mismatch(it, elem, t, "list element")
        return ListT(elem), taint

    def common_types(self, t0: T) -> list:
        """t0, then its parent classes, then the protocols they follow (for mixed lists)."""
        out = [t0]
        if isinstance(t0, InstT) and not t0.deid:
            chain, cls = [], t0.cls
            while cls in self.syms.classes:
                chain.append(cls)
                cls = self.syms.classes[cls].parent
            out += [InstT(c) for c in chain[1:]]
            for c in chain:
                out += [ProtoT(f.value) for f in self.syms.classes[c].decl.follows
                        if f.value in self.syms.protocols]
        elif isinstance(t0, AgentT) and t0.name in self.syms.agents:
            out += [ProtoT(f.value) for f in self.syms.agents[t0.name].decl.follows
                    if f.value in self.syms.protocols]
        return out

    def e_Interp(self, e: A.Interp):
        taint = False
        for part in e.parts:
            if isinstance(part, str):
                continue
            t, tt = self.expr(part)
            if isinstance(t, NoneT):
                self.err(part, "TypeError", "cannot put None into a string")
            taint = taint or tt
        return TEXT, taint

    def e_MapLit(self, e: A.MapLit):
        if not e.entries:
            return MapT(ANY, ANY), False
        taint = False
        kt0 = vt0 = None
        for k, v in e.entries:
            kt, ktaint = self.expr(k)
            vt, vtaint = self.expr(v)
            taint = taint or ktaint or vtaint
            if kt0 is None:
                kt0, vt0 = kt, vt
                if not isinstance(kt, (TextT, NumT, AnyT)):
                    self.err(k, "TypeError", f"map keys must be Text or a Number, got {kt}")
                continue
            if not self.assignable(kt0, kt):
                self.mismatch(k, kt0, kt, "map key")
            if not self.assignable(vt0, vt):
                self.mismatch(v, vt0, vt, "map value")
        return MapT(kt0, vt0), taint

    def e_Consult(self, e: A.Consult):
        pt, ptaint = self.expr(e.prompt)
        expect = self.resolve(e.expect)
        if not isinstance(pt, (TextT, AnyT)):
            self.err(e.prompt, "TypeError", f"consult() prompt must be Text, got {pt}")
        if ptaint:
            self.err(e.prompt, "PHILeak", "confidential data would be sent to an external AI model",
                     "only de-identified data may appear in a consult() prompt")
        if not self.ctx.in_agent:
            self.err(e, "SafetyCage", "consult() can only be used inside an agent action",
                     "model answers must pass through the agent's constraints and clinician sign-off")
        if isinstance(expect, NumT) and expect.tag:
            expect = NumT(expect.dims, expect.units)
        if isinstance(expect, InstT):
            ci = self.syms.classes[expect.cls]
            for fi in ci.fields.values():
                if fi.confidential:
                    self.err(e.expect, "PHILeak", f"consult() cannot return {ci.name}: field '{fi.name}' is confidential",
                             "ask the model only for clinical values, not identifying details")
                elif not isinstance(fi.type, (NumT, TextT, BoolT)) or (isinstance(fi.type, NumT) and fi.type.dims and not fi.type.units):
                    self.err(e.expect, "TypeError", f"consult() records may only hold units, Number, Text or Bool; "
                                                    f"'{fi.name}' is {fi.type}")
        elif not (isinstance(expect, (NumT, TextT, BoolT, AnyT))):
            self.err(e.expect, "TypeError", f"consult() can expect a unit, Number, Text, Bool or a class, not {expect}")
            expect = ANY
        if isinstance(expect, NumT) and expect.dims and not expect.units:
            expect = ANY
        seen = set()
        for tn in e.tools:
            mi = self.syms.functions.get(tn.name)
            if mi is None:
                self.err(tn, "NameError", f"tool '{tn.name}' is not a top-level action",
                         did_you_mean(tn.name, self.syms.functions))
                continue
            if tn.name in seen:
                self.err(tn, "TypeError", f"tool '{tn.name}' is listed twice")
            seen.add(tn.name)
            for pname, ptype in mi.params:
                if not isinstance(ptype, (NumT, TextT, BoolT)) or (isinstance(ptype, NumT) and ptype.dims and not ptype.units):
                    self.err(tn, "PHILeak" if self.phi_type(ptype) else "TypeError",
                             f"tool '{tn.name}' takes '{pname}: {ptype}'; tools may only take units, Number, Text or Bool",
                             "the model calls tools directly, so they must not receive patient records")
            if not isinstance(mi.ret, (NumT, TextT, BoolT)):
                self.err(tn, "TypeError", f"tool '{tn.name}' must return a unit, Number, Text or Bool, not {mi.ret}")
        return AnswerT(expect), False

    def e_Unary(self, e: A.Unary):
        t, taint = self.expr(e.expr)
        if e.op == "not":
            if not isinstance(t, (BoolT, AnyT)):
                self.err(e, "TypeError", f"'not' needs Bool, got {t}")
            return BOOL, taint
        if not isinstance(t, (NumT, AnyT)):
            self.err(e, "TypeError", f"cannot negate {t}")
            return ANY, taint
        return t, taint

    def special_binary(self, e, op, lt, rt):
        """Dates, enums and codes in expressions; None for everything else."""
        time = dims_of({"days": 1})
        if isinstance(lt, DateT) or isinstance(rt, DateT):
            if isinstance(lt, DateT) and isinstance(rt, DateT):
                if op == "-":
                    return NumT(time, {"days": 1})
                if op in ("==", "!=", "<", "<=", ">", ">="):
                    return BOOL
            if op in ("+", "-") and isinstance(lt, DateT) and isinstance(rt, NumT) and rt.dims == time:
                return DATE
            if op == "+" and isinstance(rt, DateT) and isinstance(lt, NumT) and lt.dims == time:
                return DATE
            self.err(e, "TypeError", f"unsupported operands for '{op}': {lt} and {rt}",
                     "dates take + or - a time (date + 7 days), and date - date gives days")
            return ANY
        for t in (lt, rt):
            if isinstance(t, (EnumT, CodeT)):
                if op in ("==", "!=") and self.assignable(lt, rt):
                    return BOOL
                self.err(e, "TypeError", f"unsupported operands for '{op}': {lt} and {rt}",
                         f"{t} values can only be compared with == and != against the same type")
                return ANY
        return None

    def s_Switch(self, s) -> None:
        st, staint = self.expr(s.subject)
        seen = set()
        for labels, body in s.cases:
            for lab in labels:
                if isinstance(st, EnumT) and isinstance(lab, A.Name) and lab.name in st.values \
                        and self.lookup(lab.name) is None:
                    lab.enum_value = (st.name, lab.name)       # case emergency -> ...
                    key = lab.name
                else:
                    lt, _ = self.expr(lab)
                    if isinstance(lt, ClassRefT) or not (self.assignable(st, lt) or self.assignable(lt, st)):
                        self.err(lab, "TypeError", f"case {lt} cannot match a switch on {st}")
                        continue
                    key = lab.name if isinstance(lab, A.Member) and isinstance(st, EnumT) else \
                        (lab.value if isinstance(lab, (A.Str, A.Num)) else None)
                if key is not None:
                    if key in seen:
                        self.err(lab, "SyntaxError", f"case {key} appears twice")
                    seen.add(key)
            saved = self.ctx.pc_taint
            self.ctx.pc_taint = saved or staint
            self.push()
            self.block(body)
            self.pop()
            self.ctx.pc_taint = saved
        if s.default is not None:
            saved = self.ctx.pc_taint
            self.ctx.pc_taint = saved or staint
            self.push()
            self.block(s.default)
            self.pop()
            self.ctx.pc_taint = saved
        elif isinstance(st, EnumT):
            missing = [v for v in st.values if v not in seen]
            s.exhaustive = not missing
            if missing:
                self.err(s, "MissingCase", f"switch on {st.name} does not handle {', '.join(missing)}",
                         "handle every value, or add 'default -> ...': a forgotten case is a silent clinical gap")

    def s_Assert(self, s) -> None:
        ct, _ = self.expr(s.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(s.cond, "TypeError", f"assert needs a Bool, got {ct}")
        if s.message is not None:
            mt, mtaint = self.expr(s.message)
            if not isinstance(mt, (TextT, AnyT)):
                self.err(s.message, "TypeError", f"assert message must be Text, got {mt}")
            if mtaint:
                self.err(s.message, "PHILeak", "assert message contains confidential data")

    def s_AssertThrows(self, s) -> None:
        self.push()
        self.block(s.body)
        self.pop()

    def s_EnumDecl(self, s) -> None:
        self.err(s, "SyntaxError", "enums are declared at the top level")

    def e_Ternary(self, e: A.Ternary):
        ct, ctaint = self.expr(e.cond)
        if not isinstance(ct, (BoolT, AnyT)):
            self.err(e.cond, "TypeError", f"condition before '?' must be Bool, got {ct}")
        at, ataint = self.expr(e.then)
        bt, btaint = self.expr(e.els)
        taint = ctaint or ataint or btaint
        if self.assignable(at, bt):
            return at, taint
        if self.assignable(bt, at):
            return bt, taint
        self.err(e, "TypeError", f"both sides of ':' must have the same type, got {at} and {bt}")
        return ANY, taint

    def e_Binary(self, e: A.Binary):
        lt, ltaint = self.expr(e.left)
        rt, rtaint = self.expr(e.right)
        taint = ltaint or rtaint
        op = e.op
        if isinstance(lt, AnyT) or isinstance(rt, AnyT):
            return (BOOL if op in ("==", "!=", "<", "<=", ">", ">=", "and", "or") else ANY), taint
        if op == "+" and (isinstance(lt, TextT) or isinstance(rt, TextT)):
            # Java-style joining: "Temperature: " + t  ("Temperature: 38.5 degC")
            other = rt if isinstance(lt, TextT) else lt
            if isinstance(other, (TextT, NumT, BoolT, EnumT, DateT, CodeT, ListT, SetT, MapT)):
                return TEXT, taint
        special = self.special_binary(e, op, lt, rt)
        if special is not None:
            return special, taint
        if op in ("and", "or"):
            for side, t in ((e.left, lt), (e.right, rt)):
                if not isinstance(t, BoolT):
                    self.err(side, "TypeError", f"'{op}' needs Bool operands, got {t}")
            return BOOL, taint
        if op in ("+", "-", "%", "<", "<=", ">", ">=", "==", "!="):
            if isinstance(lt, NumT) and isinstance(rt, NumT):
                if lt.dims != rt.dims:
                    verb = {"+": "add", "-": "subtract", "%": "take remainder of"}.get(op, "compare")
                    hint = None
                    if not lt.dims or not rt.dims:
                        hint = "a bare number has no unit; write e.g. '4000 mg' instead of '4000'"
                    self.err(e, "UnitError",
                             f"cannot {verb} {lt.describe()} and {rt.describe()}", hint)
                    return (BOOL if op not in ("+", "-", "%") else ANY), taint
                if lt.tag and rt.tag and lt.tag != rt.tag:
                    self.err(e, "NominalTypeError",
                             f"cannot mix {lt.tag} and {rt.tag} with '{op}'",
                             "they share a unit but measure different things")
                if op in ("+", "-", "%"):
                    return NumT(lt.dims, lt.units, lt.tag or rt.tag), taint
                return BOOL, taint
            if op == "+" and isinstance(lt, TextT) and isinstance(rt, TextT):
                return TEXT, taint
            if op in ("<", "<=", ">", ">=") and isinstance(lt, TextT) and isinstance(rt, TextT):
                return BOOL, taint            # alphabetical order, e.g. code ranges "A00" <= c < "C00"
            if op in ("==", "!=") and (self.assignable(lt, rt) or self.assignable(rt, lt)):
                return BOOL, taint
            self.err(e, "TypeError", f"unsupported operands for '{op}': {lt} and {rt}",
                     "use text(x) to turn a value into Text" if op == "+" else None)
            return ANY, taint
        if op in ("*", "/"):
            if isinstance(lt, NumT) and isinstance(rt, NumT):
                units, _ = combine(lt.units, rt.units, 1 if op == "*" else -1)
                return NumT(dims_of(units), units), taint
            self.err(e, "TypeError", f"unsupported operands for '{op}': {lt} and {rt}")
            return ANY, taint
        raise AssertionError(op)

    def e_UnitConv(self, e: A.UnitConv):
        t, taint = self.expr(e.obj)
        target = NumT(dims_of(e.units), dict(e.units))
        if isinstance(t, AnyT):
            return target, taint
        if not isinstance(t, NumT):
            self.err(e, "TypeError", f".to() needs a quantity, got {t}")
            return ANY, taint
        if t.dims != target.dims:
            self.err(e, "UnitError", f"cannot convert {t.describe()} to {target.describe()}")
            return ANY, taint
        return target, taint   # .to() is the explicit escape hatch: it drops the nominal tag

    def e_Index(self, e: A.Index):
        t, taint = self.expr(e.obj)
        it, itaint = self.expr(e.index)
        if isinstance(t, MapT):
            if not self.assignable(t.key, it):
                self.mismatch(e.index, t.key, it, "map key")
            return t.value, taint or itaint
        if not isinstance(it, (NumT, AnyT)) or (isinstance(it, NumT) and it.dims):
            self.err(e.index, "TypeError", f"list index must be a Number, got {it}")
        if isinstance(t, ListT):
            return t.elem, taint or itaint or self.phi_type(t.elem)
        if not isinstance(t, AnyT):
            self.err(e, "TypeError", f"cannot index {t}")
        return ANY, taint

    def std_method(self, e: A.Call, f: A.Member, ot, otaint):
        """Text, List and Map methods added in v1.1. Returns (type, taint) or None if unknown."""
        name = METHOD_ALIASES.get(f.name, f.name)
        if name not in STD_METHODS.get(type(ot).__name__, ()):
            return None
        args = [self.expr(a) if not isinstance(a, A.Lambda) else (ANY, False) for a in e.args]
        if e.kwargs and not (isinstance(ot, QueueT) and name == "push"):
            self.err(e, "TypeError", f"{f.name}() takes no named arguments")
        taint = otaint or any(t for _, t in args)

        def want(types: list, msg: str) -> bool:
            if len(args) != len(types):
                self.err(e, "TypeError", msg)
                return False
            for a, (t, _), ty in zip(e.args, args, types):
                if isinstance(t, AnyT):
                    continue
                if ty == "text" and not isinstance(t, TextT):
                    self.err(a, "TypeError", f"{f.name}() needs Text here, got {t}")
                elif ty == "number" and not (isinstance(t, NumT) and not t.dims):
                    self.err(a, "TypeError", f"{f.name}() needs a Number here, got {t}")
                elif not isinstance(ty, str) and not self.assignable(ty, t):
                    self.mismatch(a, ty, t, f"{f.name}()")
            return True

        def taint_var():
            if any(t for _, t in args) and isinstance(f.obj, A.Name):
                v = self.lookup(f.obj.name)
                if v:
                    v.taint = True

        if isinstance(ot, TextT):
            if name in ("lower", "upper", "trim"):
                want([], f"{f.name}() takes no arguments")
                return TEXT, taint
            if name in ("starts_with", "ends_with"):
                want(["text"], f"{f.name}() takes one Text")
                return BOOL, taint
            if name == "index_of":
                want(["text"], f"{f.name}() takes one Text")
                return NUMBER, taint
            if name == "replace":
                want(["text", "text"], 'replace() takes two Texts, e.g. note.replace("pt", "patient")')
                return TEXT, taint
            if name == "split":
                want(["text"], 'split() takes a separator, e.g. line.split(",")')
                return ListT(TEXT), taint
            if name == "substring":
                if not 1 <= len(args) <= 2:
                    self.err(e, "TypeError", "substring() takes a start and an optional end")
                else:
                    want(["number"] * len(args), "")
                return TEXT, taint
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, taint
            if name in ("matches", "find_all", "replace_all"):
                shape = ["text", "text"] if name == "replace_all" else ["text"]
                example = {"matches": 'mrn.matches("KBTH-[0-9]{6}")',
                           "find_all": 'note.find_all("[0-9]+ mg")',
                           "replace_all": 'note.replace_all("[0-9]{10}", "[phone]")'}[name]
                if want(shape, f"{name}() takes {'a pattern and a replacement' if name == 'replace_all' else 'one pattern'}, e.g. {example}"):
                    self.check_pattern(e.args[0])
                return {"matches": BOOL, "find_all": ListT(TEXT), "replace_all": TEXT}[name], taint
        if isinstance(ot, ListT):
            el = ot.elem
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, otaint and not self.phi_type(el)
            if name in ("first", "last"):
                want([], f"{f.name}() takes no arguments")
                return el, otaint or self.phi_type(el)
            if name == "index_of":
                want([el], f"{f.name}() takes one value")
                return NUMBER, taint
            if name == "remove_at":
                want(["number"], "remove_at() takes an index")
                return el, otaint or self.phi_type(el)
            if name == "insert":
                want(["number", el], "insert() takes an index and a value")
                taint_var()
                return NONE, False
            if name in ("sort", "reverse", "clear"):
                want([], f"{f.name}() takes no arguments")
                if name == "sort" and not isinstance(el, (NumT, TextT, AnyT)):
                    self.err(e, "TypeError", f"sort() works on lists of numbers, quantities or Text, not {el}",
                             "sort objects by a field with a loop for now")
                return NONE, False
            if name == "slice":
                if not 1 <= len(args) <= 2:
                    self.err(e, "TypeError", "slice() takes a start and an optional end")
                else:
                    want(["number"] * len(args), "")
                return ot, otaint or self.phi_type(ot)
            if name == "join":
                want(["text"], 'join() takes a separator, e.g. names.join(", ")')
                if not isinstance(el, (TextT, AnyT)):
                    self.err(e, "TypeError", f"join() needs a List<Text>, got {ot}", "map values to text first")
                return TEXT, taint
        if isinstance(ot, ListT) and name in ("filter", "map", "any", "all", "count", "sort_by"):
            if len(e.args) != 1 or not isinstance(e.args[0], A.Lambda):
                self.err(e, "TypeError", f"{name}() takes a lambda, e.g. ward.{name}(c -> c.temperature >= 38 degC)")
                return ANY, otaint
            bt, btaint = self.check_lambda(e.args[0], ot.elem, otaint or self.phi_type(ot.elem))
            if name in ("filter", "any", "all", "count") and not isinstance(bt, (BoolT, AnyT)):
                self.err(e.args[0], "TypeError", f"the lambda given to {name}() must give a Bool, got {bt}")
            if name == "filter":
                return ot, otaint or btaint
            if name == "map":
                return ListT(bt), btaint
            if name in ("any", "all"):
                return BOOL, btaint
            if name == "count":
                return NUMBER, btaint
            if not isinstance(bt, (NumT, TextT, DateT, AnyT)):
                self.err(e.args[0], "TypeError", f"sort_by() needs a number, quantity, Text or Date to sort on, got {bt}")
            return NONE, False
        if isinstance(ot, SetT):
            if name in ("add", "contains", "remove"):
                want([ot.elem], f"{name}() takes one value")
                if name == "add":
                    taint_var()
                return (BOOL, taint) if name == "contains" else (NONE, False)
            if name == "values":
                return ListT(ot.elem), otaint
            if name == "is_empty":
                return BOOL, False
        if isinstance(ot, QueueT):
            if name == "push":
                if len(args) != 1 or set(e.kwargs) - {"priority"}:
                    self.err(e, "TypeError", "push() takes a value and optionally priority:, e.g. q.push(c, priority: c.triage)")
                elif not self.assignable(ot.elem, args[0][0]):
                    self.mismatch(e.args[0], ot.elem, args[0][0], "push()")
                if "priority" in e.kwargs:
                    pt, _ = self.expr(e.kwargs["priority"])
                    if not (isinstance(pt, (EnumT, AnyT)) or (isinstance(pt, NumT) and not pt.dims)):
                        self.err(e.kwargs["priority"], "TypeError",
                                 f"priority must be an enum value (earlier values first) or a Number (lower first), got {pt}")
                taint_var()
                return NONE, False
            if name in ("pop", "peek"):
                want([], f"{name}() takes no arguments")
                return ot.elem, otaint or self.phi_type(ot.elem)
            if name == "values":
                return ListT(ot.elem), otaint
            if name == "is_empty":
                return BOOL, False
        if isinstance(ot, MapT):
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, otaint
            if name == "put":
                want([ot.key, ot.value], "put() takes a key and a value")
                taint_var()
                return NONE, False
        return None

    def dept_call(self, e: A.Call, name: str, args, kw, taint):
        if name == "find_by_id":
            if len(e.args) != 2 or not isinstance(args[0][0], ClassRefT) or args[0][0].what != "class" \
                    or not isinstance(args[1][0], (TextT, AnyT)):
                self.err(e, "TypeError", 'find_by_id() takes a class and an id, e.g. find_by_id(Child, "Child/1")')
                return ANY, taint
            return InstT(args[0][0].name), True if self.phi_type(InstT(args[0][0].name)) else taint
        if not self.syms.departments:
            self.err(e, "NameError", f"{name}() needs departments: declare one, e.g. department Paediatrics {{ staff \"Nurse\"; }}")
            return ANY, taint
        if self.ctx.in_agent or self.ctx.in_constraint:
            self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                     "agents advise; staff refer and hand over patients")
        dept = self.syms.enums["Department"]
        ref_t = InstT("Referral")

        def is_dept(t):
            return isinstance(t, AnyT) or (isinstance(t, EnumT) and t.name == "Department")

        def check_text(key, required=True):
            if key not in kw:
                if required:
                    self.err(e, "TypeError", f'{name}() needs {key}: "..."')
                return
            t, tt = kw[key]
            if not isinstance(t, (TextT, AnyT)):
                self.err(e.kwargs[key], "TypeError", f"{key}: must be Text, got {t}")
            if tt:
                self.err(e.kwargs[key], "PHILeak", f"the {key} of a {name}() contains confidential data",
                         "describe the clinical problem without names; the record id travels with it")

        if name in ("refer", "handover"):
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)) or \
                    (isinstance(args[0][0], InstT) and args[0][0].deid):
                self.err(e, "TypeError", f"{name}() needs the patient's saved record first, e.g. {name}(child, to: Paediatrics, ...)")
            if "to" not in kw or not is_dept(kw["to"][0]):
                self.err(e, "TypeError", f"{name}() needs to: a department")
            if "from" in kw and not is_dept(kw["from"][0]):
                self.err(e.kwargs["from"], "TypeError", "from: must be a department")
            check_text("reason" if name == "refer" else "note")
            extra = set(kw) - {"to", "from", "reason" if name == "refer" else "note"}
            if extra:
                self.err(e, "TypeError", f"{name}() has no parameter '{sorted(extra)[0]}'")
            return ref_t, False
        if name == "inbox":
            if len(args) != 1 or kw or not is_dept(args[0][0]):
                self.err(e, "TypeError", "inbox() takes a department, e.g. inbox(Paediatrics)")
            return ListT(ref_t), False
        if name in ("accept", "decline", "complete"):
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)) or \
                    (isinstance(args[0][0], InstT) and args[0][0].cls != "Referral"):
                self.err(e, "TypeError", f"{name}() takes a Referral, e.g. {name}(r)")
            check_text("note", required=name != "accept")
            return NONE, False
        if name == "responsible":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "responsible() takes a patient record")
            return TEXT, False
        raise AssertionError(name)

    def check_lambda(self, lam, elem, taint):
        if len(lam.params) != 1:
            self.err(lam, "TypeError", "this lambda takes one value: the list item, e.g. c -> c.age")
            return ANY, False
        pname, ptr = lam.params[0]
        if ptr is not None:
            pt = self.resolve(ptr)
            if not self.assignable(pt, elem):
                self.mismatch(lam, pt, elem, f"lambda parameter '{pname}'")
        self.push()
        self.declare(lam, pname, elem, taint)
        t = self.expr(lam.body)
        self.pop()
        return t

    def e_Lambda(self, e):
        self.err(e, "TypeError", "a lambda can only be given to filter, map, any, all, count or sort_by")
        return ANY, False

    def e_TypeExpr(self, e):
        return ANY, False

    def type_arg(self, node, what: str):
        """The type named by 'as: ...' in from_json / read_json."""
        if isinstance(node, A.TypeExpr):
            return self.resolve(node.type)
        if isinstance(node, A.Name):
            if node.name in self.syms.classes:
                return InstT(node.name)
            if node.name in self.syms.nominals:
                return self.syms.nominals[node.name]
        self.err(node, "TypeError",
                 f"{what} needs 'as: <type>', e.g. as: Child or as: List<Child>")
        return ANY

    def check_pattern(self, node) -> None:
        """A literal regular expression is checked when the program is compiled."""
        if isinstance(node, A.Str):
            import re as _re
            try:
                _re.compile(node.value)
            except _re.error as err:
                self.err(node, "RegexError", f"'{node.value}' is not a valid pattern: {err.msg}",
                         "escape special characters with a backslash, e.g. \\. for a dot")

    def check_secret_url(self, node, env_name: str) -> None:
        """A password written inside a web or database address is refused (SecretInCode)."""
        if not isinstance(node, A.Str):
            return
        import re as _re
        if _re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/@\s]*:[^/@\s]*@", node.value):
            self.err(node, "SecretInCode", "a password is written in this address",
                     f"remove it and set {env_name} in the terminal: anyone who can read the code could read it")

    def v17_call(self, e: A.Call, name: str, args, kw, taint):
        """format, random, log, http and HL7 (v1.7). Returns (type, taint)."""
        caged = self.ctx.in_agent or self.ctx.in_constraint

        def is_text(t):
            return isinstance(t, (TextT, AnyT))

        if name == "format":
            if len(args) != 1 or set(kw) - {"decimals"}:
                self.err(e, "TypeError", "format() takes one number and decimals:, e.g. format(dose, decimals: 1)")
                return TEXT, taint
            if not isinstance(args[0][0], (NumT, AnyT)):
                self.err(e.args[0], "TypeError", f"format() needs a number or quantity, got {args[0][0]}")
            d = kw.get("decimals")
            if d and not (isinstance(d[0], AnyT) or (isinstance(d[0], NumT) and not d[0].dims)):
                self.err(e.kwargs["decimals"], "TypeError", "decimals: must be a plain Number")
            return TEXT, taint
        if name in RANDOM_FUNCS:
            if caged:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agent proposals must be reproducible; randomise in the main program")
            if kw:
                self.err(e, "TypeError", f"{name}() takes no named arguments")
            if name == "random_int":
                if len(args) != 2 or not all(isinstance(t, AnyT) or (isinstance(t, NumT) and not t.dims) for t, _ in args):
                    self.err(e, "TypeError", "random_int() takes two Numbers, e.g. random_int(1, 6)")
                return NUMBER, taint
            if name == "random_seed":
                if len(args) != 1 or not (isinstance(args[0][0], AnyT) or (isinstance(args[0][0], NumT) and not args[0][0].dims)):
                    self.err(e, "TypeError", "random_seed() takes one Number, e.g. random_seed(42)")
                return NONE, False
            if len(args) != 1 or not isinstance(args[0][0], (ListT, AnyT)):
                self.err(e, "TypeError", "shuffle() takes one list, e.g. shuffle(participants)")
                return ANY, taint
            return args[0][0], taint or self.phi_type(args[0][0])
        if name == "log":
            if len(args) != 1 or set(kw) - {"level"} or not is_text(args[0][0]):
                self.err(e, "TypeError", 'log() takes one Text and an optional level:, e.g. log("ward round done", level: "info")')
                return NONE, False
            lv = e.kwargs.get("level")
            if lv is not None:
                if not isinstance(lv, A.Str):
                    self.err(lv, "TypeError", "level: must be written as Text, e.g. level: \"warning\"")
                elif lv.value not in LOG_LEVELS:
                    self.err(lv, "TypeError", f"unknown log level '{lv.value}'", "levels: " + ", ".join(LOG_LEVELS))
            if args[0][1]:
                self.err(e.args[0], "PHILeak", "confidential data reaches log()",
                         "logs are read by IT staff; log ids or counts, not patient details")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", "log() inside a branch that depends on confidential data")
            return NONE, False
        if name in HTTP_FUNCS:
            if caged:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agents propose; the main program talks to other systems")
            allowed = {"headers"} | ({"body"} if name == "http_post" else set())
            if len(args) != 1 or set(kw) - allowed or not is_text(args[0][0]) \
                    or (name == "http_post" and "body" not in kw):
                ex = 'http_get("https://lab.example/api/results")' if name == "http_get" else \
                     'http_post("https://lab.example/api/orders", body: to_json(order))'
                self.err(e, "TypeError", f"{name}() takes a URL{' and body:' if name == 'http_post' else ''}, e.g. {ex}")
                return TEXT, False
            self.check_secret_url(e.args[0], "a header such as Authorization from a file or environment")
            if "body" in kw and not is_text(kw["body"][0]):
                self.err(e.kwargs["body"], "TypeError", "body: must be Text; use to_json(x) for objects")
            if "headers" in kw and not isinstance(kw["headers"][0], (MapT, AnyT)):
                self.err(e.kwargs["headers"], "TypeError", 'headers: must be a map, e.g. {"Accept": "application/json"}')
            leaked = args[0][1] or any(t for _, t in kw.values())
            if leaked:
                self.err(e, "PHILeak", f"confidential data reaches {name}()",
                         "sending patient data to another system needs de-identification first (pseudonymize/redact)")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", f"{name}() inside a branch that depends on confidential data")
            return TEXT, False
        if name in ("hl7_field", "hl7_segments"):
            if len(args) != 2 or kw or not is_text(args[0][0]) or not is_text(args[1][0]):
                ex = 'hl7_field(msg, "PID-5.1")' if name == "hl7_field" else 'hl7_segments(msg, "OBX")'
                self.err(e, "TypeError", f"{name}() takes a message and a {'field' if name == 'hl7_field' else 'segment name'}, e.g. {ex}")
                return (TEXT if name == "hl7_field" else ListT(TEXT)), taint
            spec = e.args[1]
            phi = True
            if isinstance(spec, A.Str):
                import re as _re
                pat = r"[A-Z][A-Z0-9]{2}-[0-9]+(\.[0-9]+){0,2}" if name == "hl7_field" else r"[A-Z][A-Z0-9]{2}"
                if not _re.fullmatch(pat, spec.value):
                    self.err(spec, "TypeError", f"'{spec.value}' is not an HL7 {'field like PID-5.1' if name == 'hl7_field' else 'segment name like OBX'}")
                    phi = False
                else:
                    phi = spec.value[:3] in HL7_PHI_SEGMENTS
            return (TEXT if name == "hl7_field" else ListT(TEXT)), taint or phi
        raise AssertionError(name)

    def stdlib_call(self, e: A.Call, name: str, args, kw, taint):
        if name in ("format", "log", "http_get", "http_post", "hl7_field", "hl7_segments") or name in RANDOM_FUNCS:
            return self.v17_call(e, name, args, kw, taint)
        def need(n, msg):
            if len(args) != n:
                self.err(e, "TypeError", msg)
                return False
            return True

        def is_text(i):
            return i < len(args) and isinstance(args[i][0], (TextT, AnyT))

        def plain_number(t):
            return isinstance(t, AnyT) or (isinstance(t, NumT) and not t.dims)

        if name in FILE_WRITERS:
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agents propose; the main program writes files")
            if len(args) != 2 or kw or not is_text(0):
                self.err(e, "TypeError", f'{name}() needs a file name and a value, e.g. {name}("out.txt", text)')
                return NONE, False
            if name != "write_json" and not is_text(1):
                self.err(e.args[1], "TypeError", f"{name}() writes Text, got {args[1][0]}",
                         "use text(x), or write_json() for lists, maps and objects")
            if args[1][1] or args[0][1]:
                self.err(e.args[1], "PHILeak", f"confidential data reaches {name}()",
                         "de-identify it first: a file is an output, like print()")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", f"{name}() inside a branch that depends on confidential data")
            return NONE, False
        if name == "number":
            if need(1, 'number() takes one Text, e.g. number("38.5")') and not is_text(0):
                self.err(e.args[0], "TypeError", f"number() reads Text, got {args[0][0]}")
            return NUMBER, taint
        if name in ("is_number", "file_exists"):
            if need(1, f"{name}() takes one Text") and not is_text(0):
                self.err(e.args[0], "TypeError", f"{name}() needs Text, got {args[0][0]}")
            return BOOL, taint
        if name == "range":
            if not 1 <= len(args) <= 2 or kw or not all(plain_number(t) for t, _ in args):
                self.err(e, "TypeError", "range() takes one or two Numbers: range(5) is 0..4, range(1, 6) is 1..5")
            return ListT(NUMBER), taint
        if name == "sum":
            if not need(1, "sum() takes one list"):
                return ANY, taint
            lt = args[0][0]
            if isinstance(lt, AnyT):
                return ANY, taint
            if not isinstance(lt, ListT) or not isinstance(lt.elem, (NumT, AnyT)):
                self.err(e.args[0], "TypeError", f"sum() needs a list of numbers or quantities, got {lt}")
                return ANY, taint
            e.unit_hint = dict(lt.elem.units) if isinstance(lt.elem, NumT) else {}
            return (lt.elem if isinstance(lt.elem, NumT) else NUMBER), taint
        if name == "sqrt":
            if not need(1, "sqrt() takes one value"):
                return ANY, taint
            t = args[0][0]
            if isinstance(t, AnyT):
                return ANY, taint
            if not isinstance(t, NumT):
                self.err(e.args[0], "TypeError", f"sqrt() needs a number, got {t}")
                return ANY, taint
            if any(x % 2 for x in t.units.values()):
                self.err(e.args[0], "UnitError", f"cannot take the square root of {t.describe()}",
                         "make it a plain number first, e.g. sqrt(height / 1 cm * weight / 1 kg / 3600)")
                return ANY, taint
            units = {u: x // 2 for u, x in t.units.items()}
            return NumT(dims_of(units), units), taint
        if name == "pow":
            if need(2, "pow() takes two Numbers, e.g. pow(2, 10)"):
                for a, (t, _) in zip(e.args, args):
                    if not plain_number(t):
                        self.err(a, "TypeError", f"pow() works on plain Numbers, got {t}")
            return NUMBER, taint
        if name in ("ln", "exp", "log10", "erf", "lgamma"):
            if need(1, f"{name}() takes one plain Number, e.g. {name}(2)"):
                if not plain_number(args[0][0]):
                    self.err(e.args[0], "TypeError", f"{name}() works on plain Numbers, got {args[0][0]}",
                             "divide by the unit first, e.g. ln(creatinine / 1 mg/dL)")
            return NUMBER, taint
        if name == "read_text":
            if need(1, 'read_text() takes a file name, e.g. read_text("note.txt")') and not is_text(0):
                self.err(e.args[0], "TypeError", "read_text() needs a file name as Text")
            return TEXT, taint
        if name == "date":
            if need(1, 'date() takes Text like "2024-03-14"') and not is_text(0):
                self.err(e.args[0], "TypeError", "date() needs Text like \"2024-03-14\"")
            elif isinstance(e.args[0], A.Str):
                import datetime as _dt
                try:
                    _dt.date.fromisoformat(e.args[0].value.strip())
                except ValueError:
                    txt = e.args[0].value.strip()
                    import re as _re
                    why = ("there is no such day in the calendar" if _re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt)
                           else "write YYYY-MM-DD, e.g. 2024-03-14")
                    self.err(e.args[0], "TypeError", f"'{e.args[0].value}' is not a date: {why}")
            return DATE, taint
        if name == "today":
            need(0, "today() takes no arguments")
            return DATE, False
        if name in ("age_years", "age_months", "age_days"):
            if not 1 <= len(args) <= 2 or set(kw) - {"on"} or not all(isinstance(t, (DateT, AnyT)) for t, _ in args) \
                    or not all(isinstance(t, (DateT, AnyT)) for t, _ in kw.values()):
                self.err(e, "TypeError", f"{name}() takes a date of birth, and optionally on: a date, e.g. {name}(child.born)")
            return NUMBER, taint
        if name == "sha256":
            if need(1, "sha256() takes one piece of Text") and not is_text(0):
                self.err(e.args[0], "TypeError", "sha256() takes Text, e.g. sha256(raw + code)")
            return TEXT, taint     # a hash of PHI can be reversed by guessing: it stays confidential
        if name == "to_json":
            if need(1, "to_json() takes one value") and isinstance(args[0][0], NoneT):
                self.err(e.args[0], "TypeError", "cannot turn None into JSON")
            return TEXT, taint
        if name in ("from_json", "read_json"):
            what = f"{name}()"
            if len(args) != 1 or not is_text(0) or set(kw) != {"as"}:
                self.err(e, "TypeError", f'{what} needs Text and a type, e.g. {name}({"text" if name == "from_json" else chr(34) + "ward.json" + chr(34)}, as: List<Child>)')
                return ANY, taint
            t = self.type_arg(e.kwargs["as"], what)
            return t, taint or self.phi_type(t)
        raise AssertionError(name)

    def e_Member(self, e: A.Member):
        t, taint = self.expr(e.obj)
        if isinstance(t, AnyT):
            return ANY, taint
        if isinstance(t, ClassRefT) and t.what == "enum":
            et = self.syms.enums[t.name]
            if e.name not in et.values:
                self.err(e, "NameError", f"enum {t.name} has no value '{e.name}'",
                         did_you_mean(e.name, et.values) or "values: " + ", ".join(et.values))
                return ANY, False
            return et, False
        if isinstance(t, DateT):
            if e.name in ("year", "month", "day"):
                return NUMBER, taint
            self.err(e, "NameError", f"Date has no member '{e.name}'", "use .year, .month or .day")
            return ANY, taint
        if isinstance(t, CodeT):
            if e.name in ("code", "system", "display"):
                return TEXT, taint
            self.err(e, "NameError", f"{t} has no member '{e.name}'", "use .code, .system or .display")
            return ANY, taint
        if isinstance(t, InstT):
            ci = self.syms.classes[t.cls]
            fi = ci.fields.get(e.name)
            if fi is not None:
                e.ref_node = fi.decl
                if fi.decl.private and not self.inside_class(t.cls):
                    self.err(e, "PrivateAccess", f"'{e.name}' is private to {t.cls}",
                             "read it through one of the class's functions")
                    return ANY, False
                if t.deid and fi.confidential:
                    self.err(e, "PHILeak", f"'{e.name}' is confidential and was removed by deidentify()")
                    return ANY, False
                # field-sensitive: a PHI-carrying object's non-confidential fields are clean
                ft_taint = fi.confidential or (taint and not self.phi_type(t))
                if fi.confidential:
                    self.conf_reads.add(id(e))
                return fi.type, ft_taint or self.phi_type(fi.type)
            if e.name in ci.methods or e.name == "deidentify":
                self.err(e, "TypeError", f"'{e.name}' is an action; call it with ()")
                return ANY, taint
            self.err(e, "NameError", f"{t} has no field '{e.name}'",
                     did_you_mean(e.name, list(ci.fields) + list(ci.methods)))
            return ANY, taint
        if isinstance(t, AnswerT):
            if e.name in ("value", "reason"):
                return (t.inner if e.name == "value" else TEXT), False
        if isinstance(t, ProposalT):
            fields = {"value": t.inner, "trace": TEXT, "status": TEXT, "approved": BOOL,
                      "violations": ListT(TEXT), "conflicts": ListT(TEXT), "reviews": ListT(TEXT)}
            if e.name in fields:
                return fields[e.name], taint
        if isinstance(t, (SetT, QueueT)) and e.name == "length":
            return NUMBER, taint and not self.phi_type(t.elem)
        if isinstance(t, (ListT, TextT, MapT)) and e.name == "length":
            # the size of a list of patients is not PHI; the length of a confidential string is
            structural_only = isinstance(t, ListT) and self.phi_type(t.elem) and not self.ctx.pc_taint
            return NUMBER, taint and not structural_only
        self.err(e, "NameError", f"{t} has no member '{e.name}'")
        return ANY, taint

    # ---- calls ------------------------------------------------------------
    def defaults(self, mi) -> set:
        return {p.name for p in mi.decl.params if p.default is not None}

    def inside_class(self, owner: str) -> bool:
        st = self.ctx.self_type
        return isinstance(st, InstT) and (self.is_subclass(st.cls, owner) or self.is_subclass(owner, st.cls))

    def check_args(self, call: A.Call, params: list, what: str, agent_boundary: bool = False,
                   defaults: set | None = None) -> list:
        """Bind positional and named arguments to params; returns the taint of each argument."""
        taints = []
        bound: dict[str, tuple] = {}
        names = [p for p, _ in params]
        if len(call.args) > len(params):
            self.err(call, "TypeError", f"{what} takes {len(params)} argument(s), got {len(call.args)}")
        for (pname, _), a in zip(params, call.args):
            bound[pname] = a
        for k, a in call.kwargs.items():
            if k not in names:
                self.err(a, "TypeError", f"{what} has no parameter '{k}'")
                continue
            if k in bound:
                self.err(a, "TypeError", f"{what}: '{k}' given twice")
            bound[k] = a
        for pname, ptype in params:
            a = bound.get(pname)
            if a is None:
                if defaults and pname in defaults:
                    taints.append(False)
                    continue
                self.err(call, "TypeError", f"{what}: missing argument '{pname}'")
                continue
            at, ataint = self.expr(a)
            if not self.assignable(ptype, at):
                self.mismatch(a, ptype, at, f"argument '{pname}' of {what}")
            elif agent_boundary and ataint:
                self.err(a, "PHILeak", f"confidential data passed to agent action {what}",
                         "agents may only receive de-identified data")
            taints.append(ataint)
        while len(taints) < len(params):
            taints.append(False)
        return taints

    def call_taint(self, call: A.Call, mi: MethodInfo, self_type: T | None, taints: list, what: str) -> bool:
        """Context-sensitive taint: re-verify the callee with the caller's argument taints.

        Any PHI leak inside the callee caused by a confidential argument is reported at the
        call site. Returns whether the call's result is tainted.
        """
        if mi.returns_taint is None and mi.owner in self.syms.classes:
            self.check_method(mi, InstT(mi.owner))
        elif mi.returns_taint is None and mi.owner == "":
            self.check_method(mi, None)
        if id(mi) in self.in_progress:      # a recursive call: record who relied on the guess
            for m in self.analysis_stack[self.analysis_stack.index(mi) + 1:] if mi in self.analysis_stack else []:
                self.dependents.setdefault(id(mi), []).append(m)
        base = bool(mi.returns_taint) if mi.returns_taint is not None else True
        if not any(taints):
            return base
        key = (mi.owner, mi.name, str(self_type), tuple(taints))
        if key in self.summary_stack:
            return True   # recursion: be conservative
        if key not in self.summaries:
            self.summary_stack.add(key)
            saved_diags = self.diags
            self.diags = []
            rt = self.analyze(mi, self_type, taints)
            leaks = [d for d in self.diags if d.kind == "PHILeak" and d.severity == "error"]
            self.diags = saved_diags
            self.summary_stack.discard(key)
            self.summaries[key] = (leaks, rt)
        leaks, rt = self.summaries[key]
        if leaks:
            d = leaks[0]
            self.err(call, "PHILeak", f"passing confidential data to {what} leaks it",
                     f"inside {what} ({d.file + ':' if d.file else 'line '}{d.line}): {d.message}")
        return base or rt

    def e_Call(self, e: A.Call):
        f = e.func
        if isinstance(f, A.Member) and isinstance(f.obj, A.SuperRef):
            return self.super_call(e)
        # method calls -------------------------------------------------------
        if isinstance(f, A.Member):
            ot, otaint = self.expr(f.obj)
            if isinstance(ot, AnyT):
                for a in list(e.args) + list(e.kwargs.values()):
                    self.expr(a)
                return ANY, otaint
            if isinstance(ot, InstT):
                ci = self.syms.classes[ot.cls]
                if f.name == "deidentify":
                    if ot.deid:
                        self.warn(e, "Privacy", "value is already de-identified")
                    for k, a in e.kwargs.items():
                        if k != "standard":
                            self.err(a, "TypeError", f"deidentify() has no parameter '{k}'")
                        self.expr(a)
                    return InstT(ot.cls, deid=True), False
                mi = ci.methods.get(f.name)
                if mi is not None:
                    f.ref_node, e.ref_params = mi.decl, mi.decl.params
                if mi is None:
                    self.err(f, "NameError", f"{ot} has no action '{f.name}'",
                             did_you_mean(f.name, list(ci.methods) + ["deidentify"]))
                    return ANY, otaint
                if ot.deid and self.method_reads_phi(ci, mi):
                    self.err(f, "PHILeak", f"action '{f.name}' reads confidential fields removed by deidentify()")
                if mi.decl.private and not self.inside_class(mi.owner):
                    self.err(f, "PrivateAccess", f"'{f.name}' is private to {mi.owner}")
                taints = self.check_args(e, mi.params, f"{ot.cls}.{f.name}()", defaults=self.defaults(mi))
                self.static_contracts(e, mi, f"{ot.cls}.{f.name}()")
                if f.name == "can" and ci.decl.machine is not None and getattr(mi.decl, "generated", False) \
                        and len(e.args) == 1 and isinstance(e.args[0], A.Str):
                    evs = [ev.name for ev in ci.decl.machine.events]
                    if e.args[0].value not in evs:
                        self.err(e.args[0], "NameError", f"machine {ci.name} has no event '{e.args[0].value}'",
                                 did_you_mean(e.args[0].value, evs) or ("events: " + ", ".join(evs) if evs else None))
                return mi.ret, self.call_taint(e, mi, ot, taints, f"{ot.cls}.{f.name}()")
            if isinstance(ot, ProtoT):
                pd = self.syms.protocols[ot.name]
                sig = next((m for m in pd.methods if m.name == f.name), None)
                if sig is not None:
                    f.ref_node, e.ref_params = sig, sig.params
                if sig is None:
                    self.err(f, "NameError", f"protocol {ot.name} has no '{f.name}'",
                             did_you_mean(f.name, [m.name for m in pd.methods]))
                    return ANY, otaint
                classes, agents = self.proto_implementers(ot.name)
                params = [(p.name, self.resolve(p.type)) for p in sig.params]
                ret = self.resolve(sig.ret) if sig.ret is not None else NONE
                taints = self.check_args(e, params, f"{ot.name}.{f.name}()", agent_boundary=bool(agents))
                if agents:
                    return ProposalT(ret, self.syms.agents[agents[0]].methods.get(f.name)), False
                taint = otaint or self.phi_type(ret)
                for c in classes:
                    mi = self.syms.classes[c].methods.get(f.name)
                    if mi is not None:
                        taint = self.call_taint(e, mi, InstT(c), taints, f"{c}.{f.name}()") or taint
                return ret, taint
            if isinstance(ot, AgentT):
                ag = self.syms.agents[ot.name]
                mi = ag.methods.get(f.name)
                if mi is not None:
                    f.ref_node, e.ref_params = mi.decl, mi.decl.params
                if mi is None:
                    self.err(f, "NameError", f"agent {ot.name} has no action '{f.name}'",
                             did_you_mean(f.name, ag.methods))
                    return ANY, False
                self.check_args(e, mi.params, f"{ot.name}.{f.name}()", agent_boundary=True, defaults=self.defaults(mi))
                return ProposalT(mi.ret, mi), False
            if isinstance(ot, ListT):
                if f.name == "contains" and len(e.args) == 1 and not e.kwargs:
                    at, ataint = self.expr(e.args[0])
                    if not self.assignable(ot.elem, at):
                        self.mismatch(e.args[0], ot.elem, at, "contains()")
                    return BOOL, otaint or ataint
                if f.name == "append" and len(e.args) == 1 and not e.kwargs:
                    at, ataint = self.expr(e.args[0])
                    if not self.assignable(ot.elem, at):
                        self.mismatch(e.args[0], ot.elem, at, "append()")
                    if ataint and isinstance(f.obj, A.Name):
                        v = self.lookup(f.obj.name)
                        if v:
                            v.taint = True
                    return NONE, False
            if isinstance(ot, MapT):
                n_args = len(e.args)
                if f.name in ("has", "remove") and n_args == 1 and not e.kwargs:
                    kt, ktaint = self.expr(e.args[0])
                    if not self.assignable(ot.key, kt):
                        self.mismatch(e.args[0], ot.key, kt, f"{f.name}()")
                    return (BOOL, otaint or ktaint) if f.name == "has" else (NONE, False)
                if f.name == "get" and n_args == 2 and not e.kwargs:
                    kt, ktaint = self.expr(e.args[0])
                    dt, dtaint = self.expr(e.args[1])
                    if not self.assignable(ot.key, kt):
                        self.mismatch(e.args[0], ot.key, kt, "get() key")
                    if not self.assignable(ot.value, dt):
                        self.mismatch(e.args[1], ot.value, dt, "get() default")
                    return ot.value, otaint or ktaint or dtaint
                if f.name in ("keys", "values") and n_args == 0 and not e.kwargs:
                    return ListT(ot.key if f.name == "keys" else ot.value), otaint
            if isinstance(ot, TextT):
                if f.name == "upper" and not e.args:
                    return TEXT, otaint
                if f.name == "contains" and len(e.args) == 1:
                    at, ataint = self.expr(e.args[0])
                    if not isinstance(at, (TextT, AnyT)):
                        self.err(e.args[0], "TypeError", f"contains() needs Text, got {at}")
                    return BOOL, otaint or ataint
            got = self.std_method(e, f, ot, otaint)
            if got is not None:
                return got
            methods = sorted(set(STD_METHODS.get(type(ot).__name__, [])) |
                             set({"ListT": ["contains", "append"], "TextT": ["upper", "contains"],
                                  "MapT": ["has", "get", "remove", "keys", "values"]}.get(type(ot).__name__, [])))
            self.err(f, "NameError", f"{ot} has no action '{f.name}' (or wrong arguments)",
                     did_you_mean(f.name, methods) or (f"available: {', '.join(methods)}" if methods else None))
            return ANY, otaint
        # plain calls ----------------------------------------------------------
        ft, _ = self.expr(f)
        if isinstance(ft, AnyT):
            for a in list(e.args) + list(e.kwargs.values()):
                self.expr(a)
            return ANY, False
        if isinstance(ft, ClassRefT):
            if ft.what == "class":
                return self.construct(e, self.syms.classes[ft.name])
            if ft.what == "agent":
                if e.args or e.kwargs:
                    self.err(e, "TypeError", f"agent {ft.name}() takes no arguments")
                return AgentT(ft.name), False
            if ft.what == "enum":
                self.err(e, "TypeError", f"write an enum value as {ft.name}.{self.syms.enums[ft.name].values[0]}")
                return ANY, False
            if ft.what == "code":
                if len(e.args) != 1 or e.kwargs:
                    self.err(e, "TypeError", f'{ft.name}(...) takes the code as Text, e.g. {ft.name}("...")')
                    return CodeT(ft.name), False
                at, taint = self.expr(e.args[0])
                if not isinstance(at, (TextT, AnyT)):
                    self.err(e.args[0], "TypeError", f"{ft.name}(...) needs Text, got {at}")
                elif isinstance(e.args[0], A.Str):
                    from . import codes
                    why = codes.problem(ft.name, e.args[0].value.strip().upper() if ft.name in ("ICD10", "ICD11")
                                        else e.args[0].value.strip())
                    if why:
                        self.err(e.args[0], "CodeError", why)
                return CodeT(ft.name), taint
            nt = self.syms.nominals[ft.name]
            if len(e.args) != 1 or e.kwargs:
                self.err(e, "TypeError", f"{ft.name}(...) takes exactly one value")
                return nt, False
            at, taint = self.expr(e.args[0])
            if not self.assignable(nt, at):
                self.mismatch(e.args[0], nt, at, f"{ft.name}(...)")
            return nt, taint
        if isinstance(ft, FuncT):
            if ft.name in self.syms.functions:
                mi = self.syms.functions[ft.name]
                taints = self.check_args(e, mi.params, f"{ft.name}()", defaults=self.defaults(mi))
                self.static_contracts(e, mi, f"{ft.name}()")
                return mi.ret, self.call_taint(e, mi, None, taints, f"{ft.name}()")
            return self.builtin(e, ft.name)
        self.err(e, "TypeError", f"{ft} is not callable")
        return ANY, False

    def method_reads_phi(self, ci: ClassInfo, mi: MethodInfo) -> bool:
        conf = {f.name for f in ci.fields.values() if f.confidential}
        found = False

        def walk(n):
            nonlocal found
            if isinstance(n, A.Member) and isinstance(n.obj, A.SelfRef) and n.name in conf:
                found = True
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
            elif isinstance(n, dict):
                for x in n.values():
                    walk(x)

        walk(mi.decl.body)
        return found

    def construct(self, e: A.Call, ci: ClassInfo):
        if e.args:
            self.err(e, "TypeError", f"{ci.name}(...) needs named fields, e.g. {ci.name}(field: value)")
        taint = False
        for k, a in e.kwargs.items():
            fi = ci.fields.get(k)
            if ci.decl.machine is not None and k in ("state", "history"):
                self.err(a, "MachineError", f"machine {ci.name} always starts in '{ci.decl.machine.states[0][0]}'")
                continue
            at, ataint = self.expr(a)
            if fi is None:
                self.err(a, "NameError", f"{ci.name} has no field '{k}'", did_you_mean(k, ci.fields))
                continue
            if not self.assignable(fi.type, at):
                self.mismatch(a, fi.type, at, f"field '{ci.name}.{k}'")
                continue
            if ataint and not fi.confidential:
                if ci.has_phi:
                    # field-sensitive class: its plain fields are trusted to be clean
                    self.err(a, "PHILeak", f"confidential data stored in non-confidential field '{ci.name}.{k}'",
                             f"mark '{k}' confidential, or keep this result in a class with no confidential fields")
                else:
                    # a result worked out from confidential data is confidential as a whole
                    taint = True
            self.static_limit(a, fi)
        for fi in ci.fields.values():
            if fi.name not in e.kwargs and fi.decl.default is None:
                self.err(e, "TypeError", f"{ci.name}(...) is missing field '{fi.name}'")
        return InstT(ci.name), taint

    def const_value(self, e) -> Quantity | None:
        if isinstance(e, A.Num):
            return Quantity(e.value, dict(e.units or {}))
        if isinstance(e, A.Unary) and e.op == "-":
            q = self.const_value(e.expr)
            return Quantity(-q.value, q.units) if q else None
        return None

    def static_limit(self, arg, fi: FieldInfo) -> None:
        d = fi.decl
        if d.limit_lo is None:
            return
        q = self.const_value(arg)
        lo, hi = self.const_value(d.limit_lo), self.const_value(d.limit_hi)
        if q is None or lo is None or hi is None:
            return
        try:
            if not (lo.si() <= q.si() <= hi.si()):
                self.err(arg, "LimitError",
                         f"{q} is outside the physiological limit for '{fi.name}' ({lo} .. {hi})")
        except Exception:
            pass

    def raw_reads(self, node) -> list:
        """Confidential fields (or variables holding one as it is) used directly in an expression,
        not as inputs to a function: a function's result is a summary, its inputs stay inside."""
        raw = []

        def walk(n):
            if isinstance(n, A.Call):
                return
            if isinstance(n, A.Member) and id(n) in self.conf_reads:
                raw.append(n)
            if isinstance(n, A.Name):
                v = self.lookup(n.name)
                if v is not None and v.raw:
                    raw.append(n)
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
            elif isinstance(n, dict):
                for x in n.values():
                    walk(x)

        walk(node)
        return raw

    def declassify(self, e: A.Call, args, kw):
        """declassify(result, reason: "...") releases a clinical result worked out from confidential
        data. It never releases the confidential data itself, and every use is listed by pulse audit."""
        if len(args) != 1:
            self.err(e, "TypeError", "declassify() takes one value and a reason",
                     'fix: declassify(advice, reason: "efavirenz dose for the prescriber")')
            return ANY, False
        for k in kw:
            if k != "reason":
                self.err(e.kwargs[k], "TypeError", f"declassify() has no parameter '{k}'",
                         'fix: declassify(value, reason: "why this result may be shown")')
        reason = e.kwargs.get("reason")
        if not (isinstance(reason, A.Str) and reason.value.strip()):
            self.err(reason or e, "PHILeak", "declassify() needs a reason written as a text literal",
                     'fix: declassify(advice, reason: "efavirenz dose for the prescriber")')
        t, taint = args[0]
        arg = e.args[0]
        raw = self.raw_reads(arg)
        if raw:
            self.err(raw[0], "PHILeak", f"declassify() can't release the confidential value '{raw[0].name}' itself",
                     "declassify a result worked out from it, e.g. declassify(advice_for(drug, panel), reason: ...)")
        elif self.phi_type(t):
            self.err(arg, "PHILeak", f"declassify() can't release {t}: it has confidential fields",
                     "declassify one result, or use .deidentify() for the whole record")
        elif not taint:
            self.warn(arg, "PHILeak", "declassify() of a value that holds no confidential data",
                      "remove declassify(): nothing needs releasing")
        if raw or self.phi_type(t):
            return ANY, False          # already reported; don't repeat it at the caller
        entry = (getattr(e, "file", None), e.line, e.col, reason.value if isinstance(reason, A.Str) else "")
        if entry not in self.syms.declassified:
            self.syms.declassified.append(entry)
        return t, False

    def check_fhir_class(self, e, ci) -> None:
        for node, msg, hint in _fhir_problems(self, ci):
            self.err(e, "FhirError", msg, hint)

    def builtin(self, e: A.Call, name: str):
        args = [self.expr(a) for a in e.args]
        kw = {k: self.expr(a) for k, a in e.kwargs.items()}
        taint = any(t for _, t in args) or any(t for _, t in kw.values())
        if name == "print":
            for a, (t, tt) in zip(e.args, args):
                if tt:
                    self.err(a, "PHILeak", "confidential data reaches print()",
                             "de-identify or pseudonymize() it first; Pulse will not compile a PHI leak")
                if isinstance(t, NoneT):
                    self.err(a, "TypeError", "cannot print None")
            if self.ctx.pc_taint and not taint:
                self.err(e, "PHILeak", "print() inside a branch that depends on confidential data",
                         "this is an implicit flow: the output reveals the confidential condition")
            return NONE, False
        if name == "text":
            if len(args) != 1:
                self.err(e, "TypeError", "text() takes one argument")
            return TEXT, taint
        if name == "pseudonymize":
            if len(args) != 1:
                self.err(e, "TypeError", "pseudonymize() takes one argument")
            return TEXT, False
        if name == "declassify":
            return self.declassify(e, args, kw)
        if name == "panel":
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "panel() needs an agent Proposal first, then specialist agents")
                return NONE, False
            pt = args[0][0]
            if len(args) < 2:
                self.err(e, "TypeError", "panel() needs at least one specialist agent after the proposal")
            for a, (t, _) in zip(e.args[1:], args[1:]):
                if isinstance(t, AnyT):
                    continue
                if not isinstance(t, AgentT):
                    self.err(a, "TypeError", f"panel() reviewers must be agents, got {t}")
                    continue
                if isinstance(pt, ProposalT) and pt.source is not None:
                    reviews = self.syms.agents[t.name].reviews
                    if not any(self.constraint_binding(r, pt.source) is not None for r in reviews):
                        self.err(a, "SafetyCage", f"{t.name} has no review that applies to this {pt.inner} proposal",
                                 f"add 'review ...(x: {pt.inner}, ...)' to {t.name}")
            if kw:
                self.err(e, "TypeError", "panel() takes no named arguments")
            return NONE, False
        if name == "resolve":
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "resolve() needs a Proposal with an open conflict")
            need = {"by": TextT, "accept": BoolT, "note": TextT}
            for k, typ in need.items():
                if k not in kw:
                    self.err(e, "TypeError", "resolve() needs by: \"<clinician>\", accept: true/false, note: \"<why>\"")
                    break
                if not isinstance(kw[k][0], (typ, AnyT)):
                    self.err(e.kwargs[k], "TypeError", f"resolve() '{k}' must be {typ.name}")
            if any(t for _, t in kw.values()):
                self.err(e, "PHILeak", "resolve() note contains confidential data")
            return NONE, False
        if name in ("signoff", "administer"):
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                got = args[0][0] if args else "nothing"
                self.err(e, "SafetyCage", f"{name}() needs an agent Proposal, got {got}",
                         "only agent proposals that pass their constraints can be signed off and administered")
            if name == "signoff":
                if "by" in kw and not isinstance(kw["by"][0], (TextT, AnyT)):
                    self.err(e, "TypeError", "signoff() needs 'by: \"<clinician>\"'")
                if "role" in kw and "by" not in kw:
                    self.err(e, "TypeError", "signoff() with 'role:' also needs 'by:'",
                             "or write signoff(p) to sign as the person who is signed in")
                pt = args[0][0] if args else None
                if isinstance(pt, ProposalT) and pt.source is not None and pt.source.owner in self.syms.agents:
                    roles = self.syms.agents[pt.source.owner].decl.signoff_roles
                    if roles and "role" not in kw and "by" in kw:
                        self.err(e, "SafetyCage", f"{pt.source.owner} proposals must be signed off by "
                                                  f"{' or '.join(roles)}: add role: \"{roles[0]}\"")
                    elif roles and "role" in e.kwargs and isinstance(e.kwargs["role"], A.Str) and e.kwargs["role"].value not in roles:
                        self.err(e.kwargs["role"], "SafetyCage", f"{pt.source.owner} proposals must be signed off by "
                                                                 f"{' or '.join(roles)}, not {e.kwargs['role'].value}")
            return NONE, False
        if name in ("round", "abs", "floor", "ceil"):
            if not args or not isinstance(args[0][0], (NumT, AnyT)):
                self.err(e, "TypeError", f"{name}() needs a quantity")
                return ANY, taint
            if name == "round" and len(args) > 1 and not (isinstance(args[1][0], NumT) and not args[1][0].dims):
                self.err(e.args[1], "TypeError", "round() digits must be a Number")
            return args[0][0], taint
        if name in ("min", "max"):
            if len(args) < 2:
                self.err(e, "TypeError", f"{name}() needs at least two values")
                return ANY, taint
            t0 = args[0][0]
            for a, (t, _) in zip(e.args[1:], args[1:]):
                if not (isinstance(t0, NumT) and isinstance(t, NumT)) or t0.dims != t.dims:
                    self.err(a, "UnitError", f"{name}() of {t0} and {t}: units must have the same dimension")
            return t0, taint
        if name == "consult":
            self.err(e, "SyntaxError", "write consult(\"prompt\", expect: <type>)")
            return ANY, False
        if name == "audit_log":
            return NONE, False
        if name == "verify_audit":
            return BOOL, False
        if name == "now":
            if args or kw:
                self.err(e, "TypeError", "now() takes no arguments")
            return NumT(dims_of({"hours": 1}), {"hours": 1}), False
        if name == "wait":
            time_dims = dims_of({"hours": 1})
            if len(args) != 1 or kw or not (isinstance(args[0][0], AnyT) or
                                            (isinstance(args[0][0], NumT) and args[0][0].dims == time_dims)):
                self.err(e, "UnitError", "wait() needs one duration, e.g. wait(6 hours)")
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "wait() cannot be used inside an agent",
                         "only the main program moves the clock")
            return NONE, False
        if name in ("doses_given", "total_given"):
            if not self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() can only be used inside a constraint",
                         "it counts earlier doses from the same agent action for the same patient")
                return (NUMBER if name == "doses_given" else ANY), False
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", f"{name}() needs the patient first, e.g. {name}(c, within: 24 hours)")
            if set(kw) != {"within"}:
                self.err(e, "TypeError", f"{name}() needs 'within: <duration>', e.g. within: 24 hours")
            elif not (isinstance(kw["within"][0], NumT) and kw["within"][0].dims == dims_of({"hours": 1})):
                self.err(e.kwargs["within"], "UnitError", f"{name}() 'within' must be a duration, e.g. 24 hours")
            if name == "doses_given":
                return NUMBER, False
            dt = self.ctx.dose_type
            if not isinstance(dt, NumT):
                self.err(e, "TypeError", "total_given() needs a constraint whose value is a quantity, e.g. (dose: mg, ...)")
                return ANY, False
            return NumT(dt.dims, dt.units), False
        if name == "load":
            if len(args) != 1 or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", 'load() needs a class first, e.g. load(Child, from: "children.csv")')
                return ANY, False
            if set(kw) != {"from"} or not isinstance(kw["from"][0], TextT):
                self.err(e, "TypeError", 'load() needs \'from: "<file.csv>"\'')
            return ListT(InstT(args[0][0].name)), False
        if name == "load_fhir":
            if len(args) != 1 or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", 'load_fhir() needs a class first, e.g. load_fhir(Child, from: "ward.json")')
                return ANY, False
            if set(kw) != {"from"} or not isinstance(kw["from"][0], TextT):
                self.err(e, "TypeError", 'load_fhir() needs \'from: "<bundle.json>"\'')
            self.check_fhir_class(e, self.syms.classes[args[0][0].name])
            return ListT(InstT(args[0][0].name)), False
        if name == "export_fhir":
            if args or set(kw) != {"to"} or not isinstance(kw["to"][0], TextT):
                self.err(e, "TypeError", 'export_fhir() needs \'to: "<file.json>"\'')
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "export_fhir() cannot be used inside an agent")
            return NONE, False
        if name in STDLIB_FUNCS:
            return self.stdlib_call(e, name, args, kw, taint)
        if name in DEPT_FUNCS or name == "find_by_id":
            return self.dept_call(e, name, args, kw, taint)
        if name in ALERT_FUNCS:
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent", "agents propose; the program raises alerts")
            if name == "alerts":
                if args or kw:
                    self.err(e, "TypeError", "alerts() takes no arguments")
                return ListT(InstT("Alert")), False
            if name == "clear_alert":
                if len(args) != 1 or kw or not isinstance(args[0][0], (TextT, AnyT)):
                    self.err(e, "TypeError", 'clear_alert() takes the alert key, e.g. clear_alert("spo2")')
                return NONE, False
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)) or set(kw) - {"level", "key"} or "level" not in kw:
                self.err(e, "TypeError", 'alert() takes a message and level:, e.g. alert("SpO2 88%", level: "critical", key: "spo2")')
                return NONE, False
            if args[0][1] or any(t for _, t in kw.values()):
                self.err(e, "PHILeak", "an alert contains confidential data",
                         "alerts go to screens and pagers: say what is wrong, not who it is")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", "alert() inside a branch that depends on confidential data")
            lv = e.kwargs["level"]
            if isinstance(lv, A.Str) and lv.value not in ALERT_LEVELS:
                self.err(lv, "TypeError", f"alert level must be one of {', '.join(ALERT_LEVELS)}",
                         did_you_mean(lv.value, ALERT_LEVELS))
            return NONE, False
        top_only = {"records", "save", "choose", "pick"}
        if name in top_only and (self.ctx.in_agent or self.ctx.in_constraint):
            self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                     "agents propose; the main program saves records and talks to people")
        if name == "records":
            if len(args) != 1 or set(kw) - {"encrypted"} or not isinstance(args[0][0], TextT) or \
                    ("encrypted" in kw and not isinstance(kw["encrypted"][0], (BoolT, AnyT))):
                self.err(e, "TypeError", 'records() needs a file name, e.g. records("ward.db") or records("ward.db", encrypted: true)')
            elif isinstance(e.args[0], A.Str):
                self.check_secret_url(e.args[0], "PULSE_DB_PASSWORD")
                target = e.args[0].value
                if target.startswith(("postgres://", "postgresql://")):
                    from .store import StoreError, parse_pg_url
                    try:
                        parse_pg_url(target)
                    except StoreError as err:
                        if "password" not in str(err):
                            self.err(e.args[0], "DataError", str(err))
            return NONE, False
        if name in ("set", "queue"):
            if kw or len(args) > (1 if name == "set" else 0):
                self.err(e, "TypeError", "set() takes an optional list; queue() takes nothing")
                return ANY, taint
            if name == "queue":
                return QueueT(ANY), False
            if not args:
                return SetT(ANY), False
            lt = args[0][0]
            if not isinstance(lt, (ListT, AnyT)):
                self.err(e.args[0], "TypeError", f"set() takes a list, got {lt}")
                return ANY, taint
            return SetT(lt.elem if isinstance(lt, ListT) else ANY), taint
        if name == "versions_of":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "versions_of() takes a saved record")
            return ListT(TEXT), False
        if name == "save":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "save() needs one object, e.g. save(child)")
            elif isinstance(args[0][0], InstT) and args[0][0].deid:
                self.err(e, "TypeError", "save the full record, not a de-identified copy")
            return NONE, False
        if name == "find":
            if len(args) != 1 or kw or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", "find() needs a class, e.g. find(Child)")
                return ANY, False
            return ListT(InstT(args[0][0].name)), False
        if name == "given_doses":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "given_doses() needs one patient record")
            return ListT(TEXT), False
        if name == "id_of":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "id_of() needs one saved object")
            return TEXT, False
        if name == "has_consent":
            if len(args) != 2 or kw or not isinstance(args[1][0], (TextT, AnyT)):
                self.err(e, "TypeError", 'has_consent() needs a record and a purpose, e.g. has_consent(child, "research")')
            elif isinstance(args[0][0], InstT):
                ci = self.syms.classes[args[0][0].cls]
                fi = ci.fields.get("consent")
                if fi is None or not (isinstance(fi.type, ListT) and isinstance(fi.type.elem, TextT)):
                    self.err(e, "TypeError", f"{ci.name} needs a field 'consent: List<Text>' for has_consent()")
            return BOOL, False
        if name == "choose":
            if len(args) != 2 or kw or not isinstance(args[0][0], (TextT, AnyT)) or \
                    not (isinstance(args[1][0], ListT) and isinstance(args[1][0].elem, (TextT, AnyT))):
                self.err(e, "TypeError", 'choose() needs a question and a list of options, e.g. choose("Task?", ["Admit", "Chart"])')
            if any(t for _, t in args):
                self.err(e, "PHILeak", "choose() would show confidential data")
            return TEXT, False
        if name == "pick":
            if len(args) != 1 or not isinstance(args[0][0], ListT) or not isinstance(args[0][0].elem, InstT):
                self.err(e, "TypeError", 'pick() needs a list of records, e.g. pick(children, show: "name")')
                return ANY, False
            ci = self.syms.classes[args[0][0].elem.cls]
            show = e.kwargs.get("show")
            if not isinstance(show, A.Str) or show.value not in ci.fields:
                self.err(e, "TypeError", f'pick() needs show: "<field of {ci.name}>"',
                         "fields: " + ", ".join(ci.fields))
            for k in kw:
                if k not in ("show", "question"):
                    self.err(e.kwargs[k], "TypeError", f"pick() has no parameter '{k}'")
            return args[0][0].elem, False
        if name == "extract":
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)):
                self.err(e, "TypeError", "extract() needs a note first, e.g. extract(note, as: Vitals)")
            cls = e.kwargs.get("as")
            if set(kw) != {"as"} or not (isinstance(kw["as"][0], ClassRefT) and kw["as"][0].what == "class"):
                self.err(e, "TypeError", "extract() needs 'as: <Class>', e.g. extract(note, as: Vitals)")
                return ANY, taint
            from . import nlp
            ci = self.syms.classes[cls.name]
            for fi in ci.fields.values():
                if fi.confidential:
                    self.err(e, "PHILeak", f"extract() fills measurements only; {ci.name}.{fi.name} is confidential",
                             "use a class with just the measurements you want, e.g. class Vitals { heart_rate: bpm }")
                elif fi.name not in nlp.KNOWN_FIELDS and fi.decl.default is None:
                    self.err(e, "TypeError", f"extract() does not know how to find '{fi.name}' in a note",
                             "known: " + ", ".join(sorted(nlp.KNOWN_FIELDS)) + "; or give the field a default value")
                elif not isinstance(fi.type, (NumT, AnyT)) and fi.decl.default is None:
                    self.err(e, "TypeError", f"extract() reads numbers; '{fi.name}' is {fi.type}")
            return InstT(cls.name), taint
        if name == "mentions":
            if len(args) != 2 or kw or not all(isinstance(t, (TextT, AnyT)) for t, _ in args):
                self.err(e, "TypeError", 'mentions() needs a note and a term, e.g. mentions(note, "fever")')
            return TEXT, taint
        if name == "redact":
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)):
                self.err(e, "TypeError", "redact() needs one piece of text, e.g. redact(record.note)")
            for k, (t, _) in kw.items():
                if k != "names":
                    self.err(e.kwargs[k], "TypeError", f"redact() has no parameter '{k}'")
                elif not (isinstance(t, ListT) and isinstance(t.elem, (TextT, AnyT))):
                    self.err(e.kwargs[k], "TypeError", "redact() 'names' must be a List<Text>")
            return TEXT, False      # a sanitizer, like deidentify()
        if name == "same_patient":
            if len(args) != 2 or kw or not all(isinstance(t, (InstT, AnyT)) for t, _ in args):
                self.err(e, "TypeError", "same_patient() needs two records, e.g. same_patient(claim, dose)")
            return BOOL, False
        if name == "form":
            if len(args) != 1 or kw or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", "form() needs one class, e.g. form(Child)")
                return ANY, False
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "form() cannot be used inside an agent")
            return InstT(args[0][0].name), False
        if name == "confirm":
            if len(args) != 1 or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "confirm() needs an agent Proposal")
            for k, (t, _) in kw.items():
                if k != "role":
                    self.err(e.kwargs[k], "TypeError", f"confirm() has no parameter '{k}'")
                elif not isinstance(t, TextT):
                    self.err(e.kwargs[k], "TypeError", "confirm() 'role' must be Text")
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "confirm() cannot be used inside an agent",
                         "a person must confirm, not the agent")
            return BOOL, False
        raise AssertionError(name)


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
    from . import fhir as F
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


def check(prog: A.Program) -> tuple[list[Diagnostic], Symbols]:
    return Checker().check(prog)
