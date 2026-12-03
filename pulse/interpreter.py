"""Tree-walking interpreter for verified Pulse programs.

The interpreter only ever runs programs that passed the checker, so it does not
repeat static checks. It does enforce the runtime parts of the design: unit
conversion, physiological `limit`s on fields, `require` rules, the agent safety
cage (constraints + clinician sign-off), and a hash-chained audit log.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass, field

from . import ast as A
from .checker import AgentInfo, Checker, ClassInfo, MethodInfo, Symbols
from .errors import PulseError
from .types import NumT, T
from .model import AnthropicProvider, Expect, ModelError, ToolSpec, to_pulse_value
from .types import BoolT, InstT, TextT
from .units import Quantity, combine, dims_of, format_units, round_half_up
from .codes import Code
from datetime import date as _date


@dataclass
class Instance:
    cls: ClassInfo
    fields: dict
    deid: bool = False
    uid: int = 0          # same patient before and after deidentify(); used by dose history
    ref: str | None = None  # FHIR reference such as "Patient/p1", kept out of the fields (and so out of prints)


class NeedInput(Exception):
    """Raised by an asker that has no answer yet (used by `pulse app`)."""

    def __init__(self, kind: str, spec: dict):
        super().__init__(kind)
        self.kind, self.spec = kind, spec


def field_specs(ci: ClassInfo) -> list[dict]:
    """What a form needs to know about each field of a class."""
    specs = []
    for name, fi in ci.fields.items():
        t = fi.type
        from .types import CodeT, DateT, EnumT
        if not isinstance(t, (NumT, BoolT, TextT, EnumT, DateT, CodeT)) and fi.decl.default is not None:
            continue                 # lists and the like keep their default; set them in code
        if isinstance(t, EnumT):
            kind, unit = "text", "one of: " + ", ".join(t.values)
        elif isinstance(t, DateT):
            kind, unit = "text", "YYYY-MM-DD"
        elif isinstance(t, CodeT):
            kind, unit = "text", f"{t.system} code"
        elif isinstance(t, NumT):
            kind, unit = ("quantity", format_units(t.units)) if t.units else ("number", "")
        elif isinstance(t, BoolT):
            kind, unit = "bool", ""
        else:
            kind, unit = "text", ""
        specs.append({"name": name, "kind": kind, "unit": unit, "confidential": fi.confidential,
                      "optional": fi.decl.default is not None})
    return specs


def parse_field_text(text: str, fi) -> object:
    """Turn typed or CSV text into a value of the field's type. Raises ValueError."""
    text = text.strip()
    t = fi.type
    from .types import CodeT, DateT, EnumT
    if isinstance(t, EnumT):
        for v in t.values:
            if v.lower() == text.lower():
                return EnumVal(t.name, v)
        raise ValueError(f"'{text}' is not one of {', '.join(t.values)}")
    if isinstance(t, DateT):
        try:
            return _date.fromisoformat(text)
        except ValueError:
            raise ValueError(f"'{text}' is not a date (YYYY-MM-DD)")
    if isinstance(t, CodeT):
        from . import codes
        return codes.make(t.system, text)
    if isinstance(t, BoolT):
        low = text.lower()
        if low in ("true", "yes", "y", "1"):
            return True
        if low in ("false", "no", "n", "0"):
            return False
        raise ValueError(f"'{text}' is not yes/no")
    if isinstance(t, NumT):
        import re
        m = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)\s*(.*)", text)
        if not m:
            raise ValueError(f"'{text}' is not a number")
        value, unit_text = float(m.group(1)), m.group(2).strip()
        if not t.units:
            if unit_text:
                raise ValueError(f"'{text}' should be a plain number")
            return Quantity(value)
        if not unit_text:
            return Quantity(value, dict(t.units), t.tag)
        from .parser import Parser
        from .lexer import tokenize
        try:
            units = Parser(tokenize(unit_text)).unit_expr()
        except PulseError:
            raise ValueError(f"unknown unit '{unit_text}'")
        if dims_of(units) != dims_of(t.units):
            raise ValueError(f"'{text}' is not in {format_units(t.units)} (or a unit like it)")
        q = Quantity(value, units).convert(t.units)
        q.tag = t.tag
        return q
    return text


def _ask(prompt: str) -> str:
    """input(), but when answers come from a pipe or file, show them, so the screen reads
    like a conversation (a terminal already shows what the person types)."""
    import sys as _sys
    answer = input(prompt)
    if not _sys.stdin.isatty():
        print(answer)
    return answer


class TerminalAsker:
    """Asks the person at the terminal for form() and confirm() answers."""
    retry = True       # on a bad value, explain and ask again

    def __call__(self, kind: str, spec: dict):
        if kind == "form":
            print(f"Enter a new {spec['class']}:")
            answers = {}
            for f in spec["fields"]:
                label = f["name"] + (f" ({f['unit']})" if f["unit"] else "") + (" [yes/no]" if f["kind"] == "bool" else "")
                if f["optional"]:
                    label += " [Enter to skip]"
                answers[f["name"]] = _ask(f"  {label}: ")
            return answers
        if kind in ("choose", "pick"):
            print(spec["question"])
            for i, o in enumerate(spec["options"], start=1):
                print(f"  {i}. {o}")
            while True:
                raw = _ask("  Number: ").strip()
                if raw.isdigit() and 1 <= int(raw) <= len(spec["options"]):
                    i = int(raw) - 1
                    return spec["options"][i] if kind == "choose" else str(i)
                print("  Please type one of the numbers.")
        print(f"{spec['role']}, please review: {spec['proposal']}")
        yes = _ask("  Approve? [yes/no]: ").strip().lower() in ("y", "yes")
        name = spec["user"]["name"] if spec.get("user") else _ask("  Your name: ").strip()
        note = "" if yes else _ask("  Why not? ").strip()
        return {"approve": yes, "name": name, "note": note}


@dataclass
class ModelAnswer:
    value: object
    reason: str
    model: str


@dataclass
class AgentObj:
    info: AgentInfo


@dataclass
class Proposal:
    value: object
    trace: str
    source: str
    status: str = "pending_signoff"
    violations: list = field(default_factory=list)
    signed_by: str | None = None
    inputs: dict = field(default_factory=dict)       # the agent action's arguments
    method: object = None                            # the agent action (MethodInfo)
    conflicts: list = field(default_factory=list)    # specialist objections
    reviews: list = field(default_factory=list)      # who reviewed it and the outcome

    @property
    def approved(self) -> bool:
        return self.status == "approved"


MAX_LOOP_ITERATIONS = 10_000_000
MAX_CALL_DEPTH = 200          # the same limit as the Rust engine (engine/src/vm.rs)


# Errors a 'try { } catch (e) { }' block may handle. Safety stops (limits, the safety cage,
# sign-off rules) and the loop limit can never be caught: they always end the run.
CATCHABLE = {"Thrown", "DataError", "KeyError", "IndexError", "ArithmeticError", "ModelError", "TransitionError"}


class BreakSignal(Exception):
    pass


class ContinueSignal(Exception):
    pass


class ReturnSignal(Exception):
    def __init__(self, value, trace):
        self.value, self.trace = value, trace


class Env:
    def __init__(self, parent: "Env | None" = None):
        self.vars: dict = {}
        self.parent = parent

    def get(self, name):
        e = self
        while e is not None:
            if name in e.vars:
                return e.vars[name]
            e = e.parent
        raise KeyError(name)

    def has(self, name) -> bool:
        e = self
        while e is not None:
            if name in e.vars:
                return True
            e = e.parent
        return False

    def set(self, name, value):
        e = self
        while e is not None:
            if name in e.vars:
                e.vars[name] = value
                return
            e = e.parent
        raise KeyError(name)


class Closure:
    def __init__(self, node, env):
        self.node, self.env = node, env


class PSet:
    """Set<T>: no duplicates, kept in the order added."""
    def __init__(self, items=(), equal=None):
        self.items, self.equal = [], equal
        for x in items:
            self.add(x)

    def add(self, x):
        if not any(self.equal(x, y) for y in self.items):
            self.items.append(x)

    def __iter__(self):
        return iter(list(self.items))

    def __len__(self):
        return len(self.items)


class PQueue:
    """Queue<T>: first in, first out, unless a priority says otherwise (lower / earlier first)."""
    def __init__(self):
        self.entries, self.seq = [], 0

    def push(self, x, key):
        self.seq += 1
        self.entries.append((key, self.seq, x))
        self.entries.sort(key=lambda e: (e[0], e[1]))

    def __iter__(self):
        return iter([x for _, _, x in self.entries])

    def __len__(self):
        return len(self.entries)


@dataclass(frozen=True)
class EnumVal:
    enum: str
    name: str

    def __str__(self) -> str:
        return self.name


def fmt(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "none"
    if isinstance(v, Quantity):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(fmt(x) for x in v) + "]"
    if isinstance(v, PSet):
        return "{" + ", ".join(fmt(x) for x in v) + "}"
    if isinstance(v, PQueue):
        return "Queue[" + ", ".join(fmt(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{fmt(k)}: {fmt(x)}" for k, x in v.items()) + "}"
    if isinstance(v, Instance):
        parts = []
        for name, fi in v.cls.fields.items():
            if name not in v.fields:
                continue
            parts.append(f"{name}: " + ("<redacted>" if fi.confidential else fmt(v.fields[name])))
        prefix = f"Deidentified<{v.cls.name}>" if v.deid else v.cls.name
        return f"{prefix}(" + ", ".join(parts) + ")"
    if isinstance(v, Proposal):
        s = f"Proposal({fmt(v.value)}, status: {v.status}, because: \"{v.trace}\""
        if v.violations:
            s += ", violations: " + fmt(v.violations)
        if v.conflicts:
            s += ", conflicts: " + fmt(v.conflicts)
        return s + ")"
    if isinstance(v, AgentObj):
        return f"<agent {v.info.name}>"
    if isinstance(v, ModelAnswer):
        return f"ModelAnswer({fmt(v.value)}, reason: \"{v.reason}\")"
    return str(v)


class Interpreter:
    def __init__(self, syms: Symbols, out=print, model=None, ask=None, user: dict | None = None):
        self.syms = syms
        self.debug_hook = None              # the debugger: called before every statement (pulse debug)
        self.frames: list = [["program", None]]   # [name, env] of each running function, for the debugger
        self.user = user                    # {"name": ..., "role": ...} of the person running it, if known
        self.store = None                   # saved records, after records("file.db")
        self.consts: dict = {}              # top-level 'const' values
        self.referrals: list = []           # referrals and handovers when no records() file is open
        self.events: dict = {}              # event -> earlier values (newest last)
        self.alert_list: list = []          # Alert instances, in order raised
        self._consults: dict = {}
        self.ask = ask or TerminalAsker()   # answers form() and confirm()
        self.clock = 0.0                    # seconds since the program started (moved by wait())
        self.history: list[dict] = []       # administered doses: source, patient, value, time
        self.next_uid = 1
        self.current: tuple | None = None   # (source, dose units) while a constraint runs
        from datetime import datetime, timezone
        self.started_at = datetime.now(timezone.utc).replace(microsecond=0)
        self.fhir_base = None                # clock zero for FHIR export: the bundle time, if one was loaded
        self.model = model          # provider for consult(); created on first use
        self.out = out
        self.resolver = Checker()
        self.resolver.syms = syms
        self.audit: list[dict] = []
        from .prng import Xoshiro256
        self.rng = Xoshiro256()              # random_int / shuffle; random_seed() makes runs repeatable
                                             # and identical on every platform
        self.logs: list[dict] = []           # log(...) entries
        self.http_timeout = 15
        self.sandbox = None                  # simulator: folder for files and records that are thrown away
        self.sandbox_writes: set = set()
        key = os.environ.get("PULSE_PSEUDONYM_KEY", "pulse-dev-key-not-for-production")
        self.pseudo_key = key.encode()
        self.violations: list | None = None   # collecting inside a constraint

    # ---- helpers -----------------------------------------------------
    def fail(self, node, kind, msg, hint=None):
        raise PulseError(kind, msg, node.line, node.col, hint, file=getattr(node, "file", None))

    def coerce(self, v, t: T):
        if isinstance(t, NumT) and isinstance(v, Quantity):
            q = v.convert(t.units) if t.units else Quantity(v.value, dict(v.units), v.tag)
            q.tag = t.tag or v.tag
            return q
        return v

    def record(self, event: str, detail: dict) -> None:
        prev = self.audit[-1]["hash"] if self.audit else "0" * 64
        entry = {"seq": len(self.audit) + 1, "event": event, **detail, "prev": prev}
        entry["hash"] = hashlib.sha256((prev + json.dumps({k: v for k, v in entry.items() if k != "hash"},
                                                         sort_keys=True)).encode()).hexdigest()
        self.audit.append(entry)
        if getattr(self, "trail", None) is not None:            # pulse serve --audit FILE
            body = {k: v for k, v in entry.items() if k not in ("seq", "prev", "hash", "event")}
            if self.user:
                body["user"] = f"{self.user['name']} ({self.user['role']})"
            self.trail.append(event, body)
        if self.store is not None:
            body = {k: v for k, v in entry.items() if k not in ("seq", "prev", "hash")}
            if self.user:
                body["user"] = f"{self.user['name']} ({self.user['role']})"
            self.store.append_audit(body)

    def verify_audit(self) -> bool:
        prev = "0" * 64
        for e in self.audit:
            body = {k: v for k, v in e.items() if k != "hash"}
            if e["prev"] != prev:
                return False
            h = hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode()).hexdigest()
            if h != e["hash"]:
                return False
            prev = h
        return True

    def check_limit(self, node, ci: ClassInfo, fname: str, value, env) -> None:
        d = ci.fields[fname].decl
        if d.limit_lo is None or not isinstance(value, Quantity):
            return
        lo, hi = self.eval(d.limit_lo, env), self.eval(d.limit_hi, env)
        tol = 1e-12 * max(1.0, abs(lo.si()), abs(hi.si()), abs(value.si()))
        if not (lo.si() - tol <= value.si() <= hi.si() + tol):
            self.fail(node, "PhysiologicalLimit",
                      f"{ci.name}.{fname} = {fmt(value)} is outside the allowed range {fmt(lo)} .. {fmt(hi)}")

    # ---- saved records -------------------------------------------------------
    def to_json(self, v):
        if isinstance(v, Quantity):
            return {"q": v.value, "u": v.units}
        if isinstance(v, EnumVal):
            return {"enum": v.enum, "v": v.name}
        if isinstance(v, Code):
            return {"code": v.system, "v": v.code}
        if isinstance(v, _date):
            return {"date": v.isoformat()}
        if isinstance(v, list):
            return [self.to_json(x) for x in v]
        if isinstance(v, dict):
            return {"map": [[k, self.to_json(x)] for k, x in v.items()]}
        if isinstance(v, Instance):
            return {"obj": v.cls.name, "ref": v.ref, "fields": {k: self.to_json(x) for k, x in v.fields.items()}}
        return v

    def from_json(self, d):
        if isinstance(d, list):
            return [self.from_json(x) for x in d]
        if isinstance(d, dict):
            if "q" in d:
                return Quantity(d["q"], dict(d["u"]))
            if "enum" in d:
                return EnumVal(d["enum"], d["v"])
            if "code" in d:
                return Code(d["code"], d["v"])
            if "date" in d:
                return _date.fromisoformat(d["date"])
            if "map" in d:
                return {k: self.from_json(x) for k, x in d["map"]}
            if "obj" in d:
                ci = self.syms.classes[d["obj"]]
                inst = self.new_instance(ci, {k: self.from_json(x) for k, x in d["fields"].items() if k in ci.fields})
                inst.ref = d.get("ref")
                return inst
        return d

    def ask_at(self, e, kind: str, spec: dict):
        """self.ask(), with an error from the asker placed at the call that asked."""
        try:
            return self.ask(kind, spec)
        except PulseError as err:
            if not err.diag.line:
                err.diag.line, err.diag.col, err.diag.file = e.line, e.col, getattr(e, "file", None)
            raise

    def need_store(self, e, what: str):
        if self.store is None:
            self.fail(e, "DataError", f"{what} needs saved records: call records(\"ward.db\") first")

    def who(self) -> str | None:
        return f"{self.user['name']} ({self.user['role']})" if self.user else None

    def uses_consult(self, mi: MethodInfo) -> bool:
        key = id(mi)
        if key not in self._consults:
            found = False

            def walk(n):
                nonlocal found
                if found:
                    return
                if isinstance(n, A.Consult):
                    found = True
                    return
                if isinstance(n, list):
                    for x in n:
                        walk(x)
                elif isinstance(n, A.Node):
                    for v in vars(n).values():
                        if isinstance(v, (list, A.Node)):
                            walk(v)
            walk(mi.decl.body)
            self._consults[key] = found
        return self._consults[key]

    def pseudonym(self, text: str) -> str:
        return "anon-" + hmac.new(self.pseudo_key, text.encode(), hashlib.sha256).hexdigest()[:10]

    def new_instance(self, ci: ClassInfo, fields: dict) -> Instance:
        inst = Instance(ci, fields, uid=self.next_uid)
        self.next_uid += 1
        return inst

    def build_from_text(self, node, ci: ClassInfo, texts: dict, where: str, ready: dict | None = None) -> Instance:
        """Make an object from text values (a CSV row or a form), with every check a literal gets."""
        fields = {}
        for fname, fi in ci.fields.items():
            if ready and fname in ready:
                fields[fname] = ready[fname]
                continue
            raw = texts.get(fname)
            if raw is None or str(raw).strip() == "":
                if fi.decl.default is None:
                    self.fail(node, "DataError", f"{where}: '{fname}' is missing")
                v = self.eval(fi.decl.default, Env())
            else:
                try:
                    v = parse_field_text(str(raw), fi)
                except ValueError as err:
                    self.fail(node, "DataError", f"{where}: {fname}: {err}")
            v = self.coerce(v, fi.type)
            try:
                self.check_limit(node, ci, fname, v, Env())
            except PulseError as err:
                err.diag.message = f"{where}: {err.diag.message}"
                raise
            fields[fname] = v
        return self.new_instance(ci, fields)

    def load_csv(self, e: A.Call, ci: ClassInfo, path: str) -> list:
        import csv
        base = os.path.dirname(getattr(e, "file", None) or "")
        full = path if os.path.isabs(path) else os.path.join(base, path)
        try:
            with open(full, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
        except OSError as err:
            self.fail(e, "DataError", f"cannot read {path}: {err.strerror}")
        if rows:
            header = set(rows[0].keys())
            unknown = sorted(h for h in header if h is not None and h.strip() not in ci.fields)
            if unknown:
                self.fail(e, "DataError", f"{path}: column '{unknown[0]}' is not a field of {ci.name}",
                          "fields: " + ", ".join(ci.fields))
        out = []
        for i, row in enumerate(rows, start=2):       # row 1 is the header
            clean = {k.strip(): v for k, v in row.items() if k is not None}
            out.append(self.build_from_text(e, ci, clean, f"{os.path.basename(path)} row {i}"))
        self.record("load", {"class": ci.name, "file": os.path.basename(path), "rows": len(out), "line": e.line})
        return out

    def roles_for(self, p) -> list:
        agent = p.source.split(".")[0]
        info = self.syms.agents.get(agent)
        return list(info.decl.signoff_roles) if info else []

    @staticmethod
    def patient_of(p) -> "Instance | None":
        for v in p.inputs.values():
            if isinstance(v, Instance):
                return v
        return None

    def load_fhir(self, e: A.Call, ci: ClassInfo, path: str) -> list:
        from . import fhir as F
        base = os.path.dirname(getattr(e, "file", None) or "")
        full = path if os.path.isabs(path) else os.path.join(base, path)
        try:
            bundle = F.read_bundle(full)
        except OSError as err:
            self.fail(e, "DataError", f"cannot read {path}: {err.strerror}")
        except F.FhirError as err:
            self.fail(e, "DataError", str(err))
        sources = {n: F.source_of(fi) for n, fi in ci.fields.items()}
        kind = F.resource_kind(sources.values())
        out = []
        try:
            if kind == "Patient":
                for res in bundle.of_type("Patient"):
                    texts = {n: (bundle.patient_value(res, src) if src.startswith("Patient.")
                                 else bundle.observation_value(res, src))
                             for n, src in sources.items() if src}
                    obj = self.build_from_text(e, ci, texts, f"{bundle.name} Patient/{res.get('id')}")
                    obj.ref = f"Patient/{res.get('id')}"
                    out.append(obj)
                self.fhir_base = bundle.as_of
            elif kind == "Claim":
                for res in bundle.of_type("Claim"):
                    where = f"{bundle.name} Claim/{res.get('id')}"
                    texts, ready = {}, {}
                    for n, src in sources.items():
                        if src == "Claim.item":
                            item_ci = self.syms.classes[ci.fields[n].type.elem.cls]
                            item_src = {k: F.source_of(f) for k, f in item_ci.fields.items()}
                            items = []
                            for j, it in enumerate(bundle.claim_value(res, src), start=1):
                                t = {k: bundle.item_value(it, sp) for k, sp in item_src.items() if sp}
                                items.append(self.build_from_text(e, item_ci, t, f"{where} item {j}"))
                            ready[n] = items
                        elif src:
                            texts[n] = bundle.claim_value(res, src)
                    obj = self.build_from_text(e, ci, texts, where, ready)
                    obj.ref = bundle.claim_value(res, "Claim.patient") or None
                    out.append(obj)
            else:
                for res in bundle.of_type("MedicationAdministration"):
                    texts = {n: bundle.medadmin_value(res, src) for n, src in sources.items() if src}
                    obj = self.build_from_text(e, ci, texts, f"{bundle.name} MedicationAdministration/{res.get('id')}")
                    obj.ref = bundle.medadmin_value(res, "MedicationAdministration.patient") or None
                    out.append(obj)
        except F.FhirError as err:
            self.fail(e, "DataError", f"{bundle.name}: {err}")
        self.record("load_fhir", {"class": ci.name, "file": bundle.name, "resource": kind,
                                  "records": len(out), "line": e.line})
        return out

    def export_fhir(self, e: A.Call, path: str) -> None:
        from datetime import datetime, timezone
        from . import fhir as F
        full = self.file_path(e, path, write=True)
        start = self.fhir_base or self.started_at
        bundle = F.administrations_bundle(self.history, start)
        try:
            with open(full, "w", encoding="utf-8") as fh:
                json.dump(bundle, fh, indent=2)
                fh.write("\n")
        except OSError as err:
            self.fail(e, "DataError", f"cannot write {path}: {err.strerror}")
        self.record("export_fhir", {"file": os.path.basename(path), "doses": len(self.history), "line": e.line})
        self.out(f"Saved {len(self.history)} given dose(s) as FHIR to {os.path.basename(path)}")

    def reload_doses(self) -> None:
        """The dose history from the saved records: what any process has given, not only this one."""
        start = self.started_at.timestamp()
        self.history = [h for h in self.history if not h.get("stored")]
        for d in self.store.doses():
            self.history.append({"source": d["source"], "patient": None, "ref": d["patient"],
                                 "value": Quantity(d["value"], dict(d["units"])), "time": d["at"] - start,
                                 "by": d["by"], "trace": d["trace"], "anon": None, "stored": True})

    def given(self, patient: Instance, within: Quantity) -> list:
        source, _ = self.current
        start = self.clock - within.si()
        def same(h):
            if patient.ref is not None and h.get("ref") is not None:
                return h["ref"] == patient.ref
            return h["patient"] == patient.uid
        return [h for h in self.history if h["source"] == source and same(h) and h["time"] > start]

    def hours(self, seconds: float) -> str:
        return fmt(Quantity(round(seconds / 3600, 4), {"hours": 1}))

    # ---- api functions (pulse serve / pulse call) -------------------------
    def call_api(self, name: str, data: dict, user: dict | None = None):
        """Run one 'api function' with JSON arguments; returns JSON-ready data.

        Each call is one transaction on the saved records, like one run of a program.
        Raises PulseError (DataError for bad input) like any run.
        """
        from . import stdlib as S
        mi = self.syms.functions.get(name)
        if mi is None or not mi.decl.api:
            raise PulseError("NameError", f"there is no api function '{name}'")
        if not isinstance(data, dict):
            raise PulseError("DataError", "send the arguments as a JSON object, e.g. {\"weight\": 16}")
        names = [p for p, _ in mi.params]
        unknown = sorted(set(data) - set(names))
        if unknown:
            raise PulseError("DataError", f"'{name}' has no parameter '{unknown[0]}'",
                             hint="parameters: " + (", ".join(names) or "none"))
        kwargs = {}
        for pname, ptype in mi.params:
            if pname not in data:
                raise PulseError("DataError", f"missing parameter '{pname}' ({ptype})")
            try:
                kwargs[pname] = S.from_plain(self, data[pname], ptype, pname)
            except ValueError as err:
                raise PulseError("DataError", str(err))
        self.user = user
        if getattr(self, "store_path", None):
            from .store import open_store
            self.store = open_store(self.store_path, getattr(self, "store_key", None))
        try:
            if self.store is not None:
                if name in getattr(self, "dose_apis", (name,)):
                    self.store.lock_doses()     # one dose decision at a time, across workers and computers
                self.reload_doses()             # another worker may have given a dose since
            self.record("api_call", {"function": name, "line": mi.decl.line})
            value, _ = self.invoke(mi, None, Env(), values=([], kwargs))
        except BaseException:
            if self.store is not None:
                self.store.rollback()
                self.store = None
            raise
        if self.store is not None:
            self.store.commit()
            self.store = None
        return S.to_plain(value)

    def api_functions(self) -> list:
        """Descriptions of the api functions, for GET /api."""
        out = []
        for mi in self.syms.functions.values():
            if mi.decl.api:
                out.append({"name": mi.name, "url": f"/api/{mi.name}", "method": "POST",
                            "params": {p: str(t) for p, t in mi.params},
                            "returns": "nothing" if type(mi.ret).__name__ == "NoneT" else str(mi.ret),
                            "roles": list(mi.decl.api_roles)})
        return out

    # ---- program -----------------------------------------------------
    def init_consts(self, prog) -> None:
        """Top-level 'const' values, visible in every function, agent and test."""
        self.consts = {}
        for item in prog.items:
            if isinstance(item, A.Let) and item.const:
                v = self.eval(item.expr, Env())
                if item.type is not None:
                    v = self.coerce(v, self.resolver.resolve(item.type))
                self.consts[item.name] = v

    def run(self, prog: A.Program) -> None:
        import sys as _sys
        # room for MAX_CALL_DEPTH nested Pulse calls (each is several Python frames); the browser
        # build keeps its own lower limit, and a deeper program still stops with RecursionLimit
        if _sys.platform != "emscripten" and _sys.getrecursionlimit() < 8000:
            _sys.setrecursionlimit(8000)
        env = Env()
        self.top_env = env
        self.frames[0][1] = env
        self.init_consts(prog)
        try:
            for item in prog.items:
                if isinstance(item, A.Let) and item.const:
                    continue
                if isinstance(item, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport, A.EnumDecl, A.TestDecl, A.DepartmentDecl, A.OnDecl, A.ProtocolDecl, A.UnitDecl)):
                    continue
                self.exec(item, env)
        except BaseException:
            if self.store is not None:
                self.store.rollback()      # one run is one transaction: keep nothing from a failed run
                self.store = None
            raise
        if self.store is not None:
            self.store.commit()
            self.store = None

    def exec_block(self, stmts, env) -> None:
        for s in stmts:
            self.exec(s, env)

    def framed(self, name: str, stmts, env) -> None:
        """Run a function body as its own frame (the debugger shows the frames as a call stack)."""
        self.frames.append([name, env])
        try:
            self.exec_block(stmts, env)
        finally:
            self.frames.pop()

    def exec(self, s, env) -> None:
        if self.debug_hook is not None:
            self.debug_hook(s, env)
        if isinstance(s, A.Let):
            v = self.eval(s.expr, env)
            if s.type is not None:
                v = self.coerce(v, self.resolver.resolve(s.type))
            env.vars[s.name] = v
        elif isinstance(s, A.Assign):
            v = self.eval(s.expr, env)
            if isinstance(s.target, A.Index):
                container = self.eval(s.target.obj, env)
                key = self.key(self.eval(s.target.index, env))
                if isinstance(container, list):
                    if not isinstance(key, float) or key != int(key) or not (0 <= key < len(container)):
                        self.fail(s.target, "IndexError", f"index {fmt(key)} out of range for list of length {len(container)}")
                    container[int(key)] = v
                else:
                    container[key] = v
            elif isinstance(s.target, A.Name):
                old = env.get(s.target.name)
                if isinstance(old, Quantity) and isinstance(v, Quantity):
                    v = self.coerce(v, NumT(dims_of(old.units), old.units, old.tag))
                env.set(s.target.name, v)
            else:
                obj = self.eval(s.target.obj, env)
                fi = obj.cls.fields[s.target.name]
                v = self.coerce(v, fi.type)
                self.check_limit(s, obj.cls, fi.name, v, env)
                old = obj.fields.get(fi.name)
                obj.fields[fi.name] = v
                red = "<redacted>"
                self.record("field_update", {
                    "object": obj.cls.name, "field": fi.name,
                    "old": red if fi.confidential else fmt(old),
                    "new": red if fi.confidential else fmt(v), "line": s.line})
                if getattr(s, "check_invariant", False):
                    self.check_invariants(obj)
        elif isinstance(s, A.If):
            if self.eval(s.cond, env):
                self.exec_block(s.then, Env(env))
            elif s.els is not None:
                self.exec_block(s.els, Env(env))
        elif isinstance(s, A.For):
            seq = self.eval(s.iter, env)
            items = [self.unkey(k) for k in seq] if isinstance(seq, dict) else list(seq)
            for item in items:
                inner = Env(env)
                inner.vars[s.var] = item
                if s.value_var is not None:
                    inner.vars[s.value_var] = seq[self.key(item)]
                try:
                    self.exec_block(s.body, inner)
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
        elif isinstance(s, A.While):
            count = 0
            while self.eval(s.cond, env):
                count += 1
                if count > MAX_LOOP_ITERATIONS:
                    self.fail(s, "LoopLimit", f"loop ran more than {MAX_LOOP_ITERATIONS:,} times",
                              "clinical code must terminate; check the loop condition")
                try:
                    self.exec_block(s.body, Env(env))
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
        elif isinstance(s, A.ForC):
            scope = Env(env)
            if s.init is not None:
                self.exec(s.init, scope)
            count = 0
            while s.cond is None or self.eval(s.cond, scope):
                count += 1
                if count > MAX_LOOP_ITERATIONS:
                    self.fail(s, "LoopLimit", f"loop ran more than {MAX_LOOP_ITERATIONS:,} times",
                              "clinical code must terminate; check the loop condition")
                try:
                    self.exec_block(s.body, Env(scope))
                except BreakSignal:
                    break
                except ContinueSignal:
                    pass
                if s.update is not None:
                    self.exec(s.update, scope)
        elif isinstance(s, A.Emit):
            self.emit(s, self.eval(s.expr, env))
        elif isinstance(s, A.Switch):
            v = self.eval(s.subject, env)
            for labels, body in s.cases:
                if any(self.equal(v, self.eval(lab, env)) for lab in labels):
                    self.exec_block(body, Env(env))
                    return
            if s.default is not None:
                self.exec_block(s.default, Env(env))
        elif isinstance(s, A.Assert):
            if not self.eval(s.cond, env):
                msg = self.eval(s.message, env) if s.message is not None else "assertion failed"
                self.fail(s, "AssertionFailed", msg)
        elif isinstance(s, A.AssertThrows):
            try:
                self.exec_block(s.body, Env(env))
            except PulseError as err:
                if err.diag.kind != s.kind:
                    self.fail(s, "AssertionFailed", f"expected {s.kind}, got {err.diag.kind}: {err.diag.message}")
                self.record("expected_error", {"kind": err.diag.kind, "line": s.line})
                return
            self.fail(s, "AssertionFailed", f"expected {s.kind}, but nothing went wrong")
        elif isinstance(s, A.Throw):
            self.fail(s, "Thrown", fmt(self.eval(s.expr, env)))
        elif isinstance(s, A.Try):
            try:
                try:
                    self.exec_block(s.body, Env(env))
                except PulseError as err:
                    if s.handler is None or err.diag.kind not in CATCHABLE:
                        raise
                    self.record("error_caught", {"kind": err.diag.kind, "line": err.diag.line})
                    inner = Env(env)
                    if s.var is not None:
                        inner.vars[s.var] = err.diag.message
                    self.exec_block(s.handler, inner)
            finally:
                if s.final is not None:
                    self.exec_block(s.final, Env(env))
        elif isinstance(s, A.Break):
            raise BreakSignal()
        elif isinstance(s, A.Continue):
            raise ContinueSignal()
        elif isinstance(s, A.Return):
            v = self.eval(s.expr, env) if s.expr is not None else None
            trace = self.eval(s.because, env) if s.because is not None else None
            raise ReturnSignal(v, trace)
        elif isinstance(s, A.Object):
            self.violations.append(self.eval(s.message, env))
        elif isinstance(s, A.Require):
            if not self.eval(s.cond, env):
                msg = self.eval(s.message, env)
                if self.violations is not None:
                    self.violations.append(msg)
                else:
                    self.fail(s, "SafetyViolation", f"require failed: {msg}")
        elif isinstance(s, A.ExprStmt):
            self.eval(s.expr, env)
        elif isinstance(s, A.Fail):
            self.fail(s, s.kind, fmt(self.eval(s.message, env)))
        elif isinstance(s, A.Retry):
            from .lowering import retry_statements
            self.exec_block(retry_statements(s), Env(env))
        else:  # pragma: no cover
            raise AssertionError(type(s))

    # ---- calls -------------------------------------------------------
    def invoke(self, mi: MethodInfo, call: A.Call, env, self_val=None, bound: dict | None = None, values=None):
        depth = getattr(self, "_depth", 0)
        if depth >= MAX_CALL_DEPTH:
            self.fail(call, "RecursionLimit", "too many nested calls",
                      "a function that calls itself needs a case that stops")
        self._depth = depth + 1
        try:
            return self._invoke(mi, call, env, self_val, bound, values)
        except RecursionError:
            # same kind and message as the Rust engine
            raise PulseError("RecursionLimit", "too many nested calls", call.line, call.col,
                             "a function that calls itself needs a case that stops", file=getattr(call, "file", None))
        finally:
            self._depth = depth

    def _invoke(self, mi: MethodInfo, call: A.Call, env, self_val=None, bound: dict | None = None, values=None):
        if values is not None:
            args, kwargs = values
        else:
            args = [self.eval(a, env) for a in call.args]
            kwargs = {k: self.eval(a, env) for k, a in call.kwargs.items()}
        frame = Env()
        if self_val is not None:
            frame.vars["self"] = self_val
            frame.vars[" owner"] = mi.owner      # for super.m(): the class this method is written in
        for i, ((pname, ptype), p) in enumerate(zip(mi.params, mi.decl.params)):
            if i < len(args):
                v = args[i]
            elif pname in kwargs:
                v = kwargs[pname]
            else:
                v = self.eval(p.default, Env())
            frame.vars[pname] = self.coerce(v, ptype)
        if bound is not None:
            bound.update({pname: frame.vars[pname] for pname, _ in mi.params})
        where = f"{mi.owner}.{mi.name}" if getattr(mi, "owner", None) else mi.name
        decl = mi.decl
        for c in decl.requires:
            self.check_contract(c, where, frame)
        value, trace = None, None
        try:
            self.framed(where, decl.body, frame)
        except ReturnSignal as r:
            value, trace = self.coerce(r.value, mi.ret), r.trace
        if decl.ensures:
            post = Env(frame)
            post.vars["result"] = value
            for c in decl.ensures:
                self.check_contract(c, where, post)
        if isinstance(self_val, Instance) and not decl.private and mi.owner in self.syms.classes:
            self.check_invariants(self_val)
        return value, trace

    def check_contract(self, c, where: str, env) -> None:
        if not self.eval(c.cond, env):
            msg = f"{where}: {fmt(self.eval(c.message, env))}" if c.message is not None else f"{where}: {c.kind} {c.text}"
            self.fail(c, "ContractViolation", msg)

    def invariants_of(self, ci) -> list:
        cache = self.__dict__.setdefault("_invariants", {})
        if ci.name not in cache:
            out, c, seen = [], ci, set()
            while c is not None and c.name not in seen:
                seen.add(c.name)
                out = list(c.decl.invariants) + out
                c = self.syms.classes.get(c.parent) if c.parent else None
            cache[ci.name] = out
        return cache[ci.name]

    def check_invariants(self, obj) -> None:
        invs = self.invariants_of(obj.cls)
        if invs:
            env = Env()
            env.vars["self"] = obj
            env.vars[" owner"] = obj.cls.name
            for c in invs:
                self.check_contract(c, obj.cls.name, env)

    def call_agent(self, agent: AgentObj, mi: MethodInfo, call: A.Call, env) -> Proposal:
        inputs: dict = {}
        values = ([self.eval(a, env) for a in call.args], {k: self.eval(a, env) for k, a in call.kwargs.items()})
        if self.uses_consult(mi):
            for v in values[0] + list(values[1].values()):
                if isinstance(v, Instance) and isinstance(v.fields.get("consent"), list) \
                        and "ai" not in v.fields["consent"]:
                    p = Proposal(None, "not run: no consent for AI", f"{agent.info.name}.{mi.name}",
                                 status="blocked", violations=["consent: the patient has not consented to AI (\"ai\")"],
                                 method=mi)
                    self.record("proposal", {"source": p.source, "value": "none", "status": "blocked",
                                             "trace": p.trace, "line": call.line})
                    return p
        value, trace = self.invoke(mi, call, env, agent, bound=inputs, values=values)
        p = Proposal(value, trace, f"{agent.info.name}.{mi.name}", inputs=inputs, method=mi)
        for c in agent.info.constraints:
            binding = self.resolver.constraint_binding(c, mi)
            if binding is None:
                continue
            frame = Env()
            frame.vars[c.param] = self.coerce(value, c.type)
            for cname, aname in binding.items():
                frame.vars[cname] = inputs[aname]
            saved, self.violations = self.violations, []
            saved_cur, self.current = self.current, (p.source, getattr(c.type, "units", None))
            try:
                self.framed(f"constraint {c.name}", c.decl.body, frame)
                found = self.violations
            finally:
                self.violations, self.current = saved, saved_cur
            p.violations.extend(f"{c.name}: {m}" for m in found)
        if p.violations:
            p.status = "blocked"
        self.record("proposal", {"source": p.source, "value": fmt(value), "status": p.status,
                                 "trace": trace, "line": call.line})
        return p

    def panel(self, e: A.Call, p: Proposal, reviewers: list) -> None:
        """Ask each specialist agent to review a proposal; any objection opens a conflict."""
        if p.status == "blocked":
            return   # already stopped by the proposing agent's own constraints
        for agent in reviewers:
            ran = False
            for r in agent.info.reviews:
                binding = self.resolver.constraint_binding(r, p.method) if p.method else None
                if binding is None:
                    continue
                ran = True
                frame = Env()
                frame.vars["self"] = agent
                frame.vars[r.param] = self.coerce(p.value, r.type)
                for cname, aname in binding.items():
                    frame.vars[cname] = p.inputs[aname]
                saved, self.violations = self.violations, []
                try:
                    self.exec_block(r.decl.body, frame)
                    found = self.violations
                finally:
                    self.violations = saved
                who = f"{agent.info.name}.{r.name}"
                for m in found:
                    p.conflicts.append(f"{who}: {m}")
                p.reviews.append(f"{who}: {'objects' if found else 'agrees'}")
                self.record("review", {"source": p.source, "reviewer": who,
                                       "outcome": "objects" if found else "agrees",
                                       "objections": found, "line": e.line})
            if not ran:
                self.fail(e, "SafetyCage", f"{agent.info.name} has no review that applies to {p.source}")
        if p.conflicts and p.status == "pending_signoff":
            p.status = "conflict"

    def eval_call(self, e: A.Call, env):
        f = e.func
        if isinstance(f, A.Member) and isinstance(f.obj, A.SuperRef):
            parent = self.syms.classes[env.get(" owner")].parent
            return self.invoke(self.syms.classes[parent].methods[f.name], e, env, env.get("self"))[0]
        if isinstance(f, A.Member):
            obj = self.eval(f.obj, env)
            name = f.name
            if isinstance(obj, Instance):
                if name == "deidentify":
                    kept = {k: v for k, v in obj.fields.items() if not obj.cls.fields[k].confidential}
                    std = self.eval(e.kwargs["standard"], env) if "standard" in e.kwargs else "HIPAA_SAFE_HARBOR"
                    self.record("deidentify", {"object": obj.cls.name, "standard": std, "line": e.line})
                    return Instance(obj.cls, kept, deid=True, uid=obj.uid, ref=obj.ref)
                return self.invoke(obj.cls.methods[name], e, env, obj)[0]
            if isinstance(obj, AgentObj):
                return self.call_agent(obj, obj.info.methods[name], e, env)
            from .checker import METHOD_ALIASES
            name = METHOD_ALIASES.get(name, name)
            if isinstance(obj, (PSet, PQueue)):
                return self.collection_method(e, obj, name, env)
            if isinstance(obj, (list, dict, str)) and name not in ("contains", "append", "keys", "values",
                                                                    "has", "remove", "get", "upper"):
                return self.std_method(e, obj, name, [self.eval(a, env) for a in e.args])
            if isinstance(obj, list):
                arg = self.eval(e.args[0], env)
                if name == "contains":
                    return any(self.equal(x, arg) for x in obj)
                if name == "append":
                    obj.append(arg)
                    return None
            if isinstance(obj, dict):
                if name == "keys":
                    return [self.unkey(k) for k in obj]
                if name == "values":
                    return list(obj.values())
                k = self.key(self.eval(e.args[0], env))
                if name == "has":
                    return k in obj
                if name == "remove":
                    obj.pop(k, None)
                    return None
                if name == "get":
                    return obj[k] if k in obj else self.eval(e.args[1], env)
            if isinstance(obj, str):
                if name == "upper":
                    return obj.upper()
                if name == "contains":
                    return self.eval(e.args[0], env) in obj
            raise AssertionError(name)
        if isinstance(f, A.Name):
            n = f.name
            if n in self.syms.classes:
                ci = self.syms.classes[n]
                fields = {}
                for fname, fi in ci.fields.items():
                    if fname in e.kwargs:
                        v = self.eval(e.kwargs[fname], env)
                    else:
                        v = self.eval(fi.decl.default, env)
                    v = self.coerce(v, fi.type)
                    self.check_limit(e.kwargs.get(fname, e), ci, fname, v, env)
                    fields[fname] = v
                inst = self.new_instance(ci, fields)
                self.check_invariants(inst)
                return inst
            if n in self.syms.agents:
                return AgentObj(self.syms.agents[n])
            if n in ("ICD10", "ICD11", "LOINC", "SNOMED") and not env.has(n):
                from . import codes
                text = self.eval(e.args[0], env)
                try:
                    return codes.make(n, text)
                except ValueError as err:
                    self.fail(e, "DataError", str(err))
            if n in self.syms.nominals:
                return self.coerce(self.eval(e.args[0], env), self.syms.nominals[n])
            if n in self.syms.functions:
                return self.invoke(self.syms.functions[n], e, env)[0]
            return self.builtin(n, e, env)
        raise AssertionError(type(f))

    def call_closure(self, clo: Closure, value):
        inner = Env(clo.env)
        inner.vars[clo.node.params[0][0]] = value
        return self.eval(clo.node.body, inner)

    def collection_method(self, e, obj, name, env):
        args = [self.eval(a, env) for a in e.args]
        if isinstance(obj, PSet):
            if name == "add":
                obj.add(args[0])
                return None
            if name == "contains":
                return any(self.equal(args[0], y) for y in obj.items)
            if name == "remove":
                obj.items = [y for y in obj.items if not self.equal(args[0], y)]
                return None
            if name == "values":
                return list(obj.items)
            if name == "is_empty":
                return not obj.items
        if isinstance(obj, PQueue):
            if name == "push":
                key = (1, 0.0)
                if "priority" in e.kwargs:
                    p = self.eval(e.kwargs["priority"], env)
                    key = (0, float(self.syms.enums[p.enum].values.index(p.name))) if isinstance(p, EnumVal) \
                        else (0, p.value)
                obj.push(args[0], key)
                return None
            if name in ("pop", "peek"):
                if not obj.entries:
                    self.fail(e, "IndexError", f"{name}() of an empty queue", "check q.is_empty() first")
                return obj.entries.pop(0)[2] if name == "pop" else obj.entries[0][2]
            if name == "values":
                return list(obj)
            if name == "is_empty":
                return not obj.entries
        raise AssertionError(name)

    def std_method(self, e, obj, name, args):
        def idx(q, size, allow_end=False):
            i = q.value
            limit = size + (1 if allow_end else 0)
            if i != int(i) or not (0 <= i < limit):
                self.fail(e, "IndexError", f"index {fmt(q)} out of range for length {size}")
            return int(i)
        if isinstance(obj, str):
            if name == "lower":
                return obj.lower()
            if name == "upper":
                return obj.upper()
            if name == "trim":
                return obj.strip()
            if name == "starts_with":
                return obj.startswith(args[0])
            if name == "ends_with":
                return obj.endswith(args[0])
            if name == "index_of":
                return Quantity(float(obj.find(args[0])))
            if name == "replace":
                return obj.replace(args[0], args[1])
            if name == "split":
                if args[0] == "":
                    self.fail(e, "ArithmeticError", "split() needs a separator that is not empty")
                return obj.split(args[0])
            if name == "substring":
                a = idx(args[0], len(obj), allow_end=True)
                b = idx(args[1], len(obj), allow_end=True) if len(args) > 1 else len(obj)
                return obj[a:max(a, b)]
            if name == "is_empty":
                return obj == ""
            if name in ("matches", "find_all", "replace_all"):
                import re as _re
                from .patterns import bad_message, pattern_problem, replacement_problem
                why = pattern_problem(args[0])
                if why:
                    self.fail(e, "DataError", bad_message(args[0], why))
                try:
                    pat = _re.compile(args[0])
                except _re.error as err:
                    self.fail(e, "DataError", bad_message(args[0]), err.msg)
                if name == "matches":
                    return pat.fullmatch(obj) is not None
                if name == "find_all":
                    return [m.group(0) for m in pat.finditer(obj)]
                # $1 in the replacement means the first group, as in Java and PHP
                why = replacement_problem(args[1], pat.groups)
                if why:
                    self.fail(e, "DataError", why)
                repl = _re.sub(r"\$(\d+)", r"\\g<\1>", args[1].replace("\\", "\\\\"))
                try:
                    return pat.sub(repl, obj)
                except (_re.error, IndexError) as err:
                    self.fail(e, "DataError", f"bad replacement '{args[1]}': {err}")
        if isinstance(obj, list) and name in ("filter", "map", "any", "all", "count", "sort_by"):
            clo = args[0]
            if name == "filter":
                return [x for x in obj if self.call_closure(clo, x)]
            if name == "map":
                return [self.call_closure(clo, x) for x in obj]
            if name == "any":
                return any(self.call_closure(clo, x) for x in obj)
            if name == "all":
                return all(self.call_closure(clo, x) for x in obj)
            if name == "count":
                return Quantity(float(sum(1 for x in obj if self.call_closure(clo, x))))
            keys = [self.call_closure(clo, x) for x in obj]
            order = sorted(range(len(obj)), key=lambda i: keys[i].si() if isinstance(keys[i], Quantity) else keys[i])
            obj[:] = [obj[i] for i in order]
            return None
        if isinstance(obj, list):
            if name == "is_empty":
                return not obj
            if name in ("first", "last"):
                if not obj:
                    self.fail(e, "IndexError", f"{name}() of an empty list")
                return obj[0] if name == "first" else obj[-1]
            if name == "index_of":
                return Quantity(float(next((i for i, x in enumerate(obj) if self.equal(x, args[0])), -1)))
            if name == "remove_at":
                return obj.pop(idx(args[0], len(obj)))
            if name == "insert":
                obj.insert(idx(args[0], len(obj), allow_end=True), args[1])
                return None
            if name == "sort":
                if obj and isinstance(obj[0], Quantity):
                    obj.sort(key=lambda q: q.si())
                else:
                    obj.sort()
                return None
            if name == "reverse":
                obj.reverse()
                return None
            if name == "clear":
                obj.clear()
                return None
            if name == "slice":
                a = idx(args[0], len(obj), allow_end=True)
                b = idx(args[1], len(obj), allow_end=True) if len(args) > 1 else len(obj)
                return obj[a:max(a, b)]
            if name == "join":
                return args[0].join(obj)
        if isinstance(obj, dict):
            if name == "is_empty":
                return not obj
            if name == "put":
                obj[self.key(args[0])] = args[1]
                return None
        raise AssertionError(name)

    # ---- events and alerts ------------------------------------------------------
    MAX_EVENT_HISTORY = 100
    MAX_EVENT_DEPTH = 20

    def emit(self, node, value) -> None:
        handlers = self.syms.handlers.get(node.event, [])
        before = self.events.setdefault(node.event, [])
        depth = getattr(self, "_emit_depth", 0)
        if depth >= self.MAX_EVENT_DEPTH:
            self.fail(node, "LoopLimit", f"events emitted inside handlers went {depth} deep",
                      "a handler that emits its own event loops forever")
        self._emit_depth = depth + 1
        ran = 0
        try:
            for h in handlers:
                frame = Env()
                frame.vars[h.params[0].name] = value
                if len(h.params) == 2:
                    frame.vars[h.params[1].name] = list(before)
                if h.cond is not None and not self.eval(h.cond, frame):
                    continue
                ran += 1
                try:
                    self.framed(f"on {h.event}", h.body, frame)
                except ReturnSignal:
                    pass
        finally:
            self._emit_depth = depth
        before.append(value)
        del before[:-self.MAX_EVENT_HISTORY]
        self.record("event", {"event": node.event, "handlers_run": ran, "line": node.line})

    def alerts(self, n, e: A.Call, env):
        args = [self.eval(a, env) for a in e.args]
        kw = {k: self.eval(a, env) for k, a in e.kwargs.items()}
        if n == "alerts":
            return list(self.alert_list)
        if n == "clear_alert":
            for a in self.alert_list:
                if a.fields["key"] == args[0] and a.fields["status"] == "active":
                    a.fields["status"] = "cleared"
                    self.record("alert_cleared", {"key": args[0], "line": e.line})
            return None
        from .checker import ALERT_LEVELS
        level, key = kw["level"], kw.get("key", "")
        if level not in ALERT_LEVELS:
            self.fail(e, "DataError", f"alert level must be one of {', '.join(ALERT_LEVELS)}")
        if key and any(a.fields["key"] == key and a.fields["status"] == "active" for a in self.alert_list):
            return None                     # already raised and not cleared: no repeat (alarm fatigue)
        ci = self.syms.classes["Alert"]
        hours = round(self.clock / 3600, 4)
        self.alert_list.append(self.new_instance(ci, {
            "message": args[0], "level": level, "key": key, "status": "active", "at_hours": Quantity(hours)}))
        self.out(f"ALERT [{level}] {args[0]}")
        self.record("alert", {"level": level, "key": key, "message": args[0], "line": e.line})
        return None

    # ---- departments: referrals and handovers ----------------------------------
    def all_referrals(self) -> list:
        if self.store is None:
            return list(self.referrals)
        ci = self.syms.classes["Referral"]
        out = []
        for rid, data in self.store.find("Referral"):
            inst = self.new_instance(ci, {k: self.from_json(v) for k, v in data.items() if k in ci.fields})
            inst.ref = rid
            out.append(inst)
        return out

    def keep(self, r) -> None:
        if self.store is not None:
            if r.ref is None:
                r.ref = self.store.new_id("Referral")
            self.store.save(r.ref, "Referral", {k: self.to_json(v) for k, v in r.fields.items()}, self.who())
        elif r.ref is None:
            r.ref = f"Referral/{len(self.referrals) + 1}"
            self.referrals.append(r)

    def departments(self, n, e: A.Call, env):
        if n == "find_by_id":
            ci = self.syms.classes[e.args[0].name]
            rid = self.eval(e.args[1], env)
            self.need_store(e, "find_by_id()")
            for ref, d in self.store.find(ci.name):
                if ref == rid:
                    inst = self.new_instance(ci, {k: self.from_json(v) for k, v in d.items() if k in ci.fields})
                    inst.ref = ref
                    self.record("view", {"record": ref, "line": e.line})
                    return inst
            self.fail(e, "DataError", f"there is no {ci.name} with id {rid}")
        args = [self.eval(a, env) for a in e.args]
        kw = {k: self.eval(a, env) for k, a in e.kwargs.items()}
        who = self.who() or ""
        if n in ("refer", "handover"):
            patient = args[0]
            if patient.ref is None and self.store is not None:
                self.fail(e, "DataError", f"save() the record before {n}(): the referral points to its id")
            pid = patient.ref or f"{patient.cls.name}#{patient.uid}"
            src = kw["from"].name if "from" in kw else (self.user or {}).get("department", "")
            ci = self.syms.classes["Referral"]
            r = self.new_instance(ci, {
                "patient": pid, "kind": "referral" if n == "refer" else "handover", "from": src,
                "to": kw["to"].name, "reason": kw.get("reason", kw.get("note", "")), "status": "open",
                "sent_by": who, "handled_by": "", "note": "", "sent": self.today()})
            self.keep(r)
            self.record(n, {"referral": r.ref, "patient": pid, "from": src, "to": kw["to"].name, "line": e.line})
            return r
        if n == "inbox":
            dept = args[0].name
            return [r for r in self.all_referrals() if r.fields["to"] == dept and r.fields["status"] in ("open", "accepted")]
        if n in ("accept", "decline", "complete"):
            r = args[0]
            dept = self.syms.departments.get(r.fields["to"])
            if self.user and dept is not None and dept.roles and self.user["role"] not in dept.roles:
                self.fail(e, "SafetyCage", f"{self.user['name']} ({self.user['role']}) cannot {n} for "
                                           f"{dept.name}; its staff are {', '.join(dept.roles)}")
            want = {"accept": ("open",), "decline": ("open",), "complete": ("accepted",)}[n]
            if r.fields["status"] not in want:
                self.fail(e, "DataError", f"{r.ref} is '{r.fields['status']}', so it cannot be {n}d"
                          + (": accept() it first" if n == "complete" else ""))
            r.fields["status"] = {"accept": "accepted", "decline": "declined", "complete": "done"}[n]
            r.fields["handled_by"] = who
            if "note" in kw:
                r.fields["note"] = kw["note"]
            self.keep(r)
            self.record(n, {"referral": r.ref, "department": r.fields["to"], "line": e.line})
            return None
        if n == "responsible":
            patient = args[0]
            pid = patient.ref or f"{patient.cls.name}#{patient.uid}"
            owner = ""
            for r in self.all_referrals():
                if r.fields["patient"] == pid and r.fields["kind"] == "handover" and r.fields["status"] in ("accepted", "done"):
                    owner = r.fields["to"]
            return owner
        raise AssertionError(n)

    def today(self):
        """The real date, moved on by wait() in the program's simulated clock."""
        from datetime import timedelta
        return (self.started_at + timedelta(seconds=self.clock)).date()

    def run_tests(self, prog) -> list:
        """Run every 'test "name" { }' block; returns [(name, None | PulseError)]."""
        results = []
        self.init_consts(prog)
        for t in self.syms.tests:
            self.clock, self.history = 0.0, []
            try:
                self.exec_block(t.body, Env())
                results.append((t.name, None))
            except PulseError as err:
                results.append((t.name, err))
        return results

    def file_path(self, e, path: str, write: bool = False) -> str:
        base = os.path.dirname(getattr(e, "file", None) or "")
        real = path if os.path.isabs(path) else os.path.join(base, path)
        if self.sandbox is None:
            return real
        # Simulator: writes go to a throwaway folder; reads see those writes first.
        safe = os.path.normpath(path).lstrip(os.sep).replace("..", "_")
        shadow = os.path.join(self.sandbox, "files", safe)
        if write:
            os.makedirs(os.path.dirname(shadow), exist_ok=True)
            if not os.path.exists(shadow) and os.path.isfile(real):
                import shutil
                shutil.copyfile(real, shadow)      # append_text continues the real file's content
            self.sandbox_writes.add(safe)
            return shadow
        return shadow if os.path.exists(shadow) else real

    def stdlib(self, n, e: A.Call, env):
        from . import stdlib as S
        if n in ("from_json", "read_json"):
            t = self.resolver.type_arg(e.kwargs["as"], n)
            src = self.eval(e.args[0], env)
            if n == "read_json":
                try:
                    with open(self.file_path(e, src), encoding="utf-8-sig") as fh:
                        src = fh.read()
                except OSError as err:
                    self.fail(e, "DataError", f"cannot read {src}: {err.strerror}")
            try:
                data = json.loads(src)
            except ValueError as err:
                self.fail(e, "DataError", "not valid JSON: check the brackets, quotes, commas and numbers", str(err))
            try:
                v = S.from_plain(self, data, t)
            except ValueError as err:
                self.fail(e, "DataError", f"JSON does not match {t}: {err}")
            self.record("read_json", {"type": str(t), "line": e.line})
            return v
        args = [self.eval(a, env) for a in e.args]
        if n in ("format", "random_int", "shuffle", "random_seed", "log", "http_get", "http_post",
                 "hl7_field", "hl7_segments"):
            return self.v17(n, e, env, args)
        if n == "number":
            from .types import NumT as _N
            try:
                return parse_field_text(args[0], type("F", (), {"type": _N()})())
            except ValueError:
                self.fail(e, "DataError", f"'{args[0]}' is not a number")
        if n == "is_number":
            import re
            return re.fullmatch(r"\s*[-+]?\d+(\.\d+)?\s*", args[0]) is not None
        if n == "range":
            a, b = (0.0, args[0].value) if len(args) == 1 else (args[0].value, args[1].value)
            if b - a > MAX_LOOP_ITERATIONS:
                self.fail(e, "LoopLimit", f"range() of more than {MAX_LOOP_ITERATIONS:,} numbers")
            out, x = [], a
            while x < b - 1e-9:
                out.append(Quantity(float(x)))
                x += 1
            return out
        if n == "sum":
            units = getattr(e, "unit_hint", {}) or {}
            total = Quantity(0.0, dict(units))
            for q in args[0]:
                total = Quantity(total.value + q.convert(total.units).value, dict(total.units), q.tag) \
                    if total.units or not q.units else q.convert(q.units)
            return total
        if n == "sqrt":
            import math
            q = args[0]
            if q.value < 0:
                self.fail(e, "ArithmeticError", "square root of a negative number")
            return Quantity(math.sqrt(q.value), {u: x // 2 for u, x in q.units.items()})
        if n in ("erf", "lgamma"):
            import math
            x = float(args[0].value)
            if n == "lgamma" and x <= 0 and x == int(x):
                self.fail(e, "ArithmeticError", "lgamma() is undefined at 0 and negative whole numbers")
            return Quantity(math.erf(x) if n == "erf" else math.lgamma(x))
        if n in ("ln", "exp", "log10"):
            import math
            x = float(args[0].value)
            if n != "exp" and x <= 0:
                self.fail(e, "ArithmeticError", f"{n}() of a number that is not above 0")
            try:
                return Quantity({"ln": math.log, "exp": math.exp, "log10": math.log10}[n](x))
            except OverflowError:
                self.fail(e, "ArithmeticError", f"{n}() result is too large")
        if n == "pow":
            try:
                v = float(args[0].value) ** float(args[1].value)
            except (OverflowError, ZeroDivisionError):
                self.fail(e, "ArithmeticError", "pow() result is too large or undefined")
            if isinstance(v, complex):
                self.fail(e, "ArithmeticError", "pow() of a negative number to a fraction")
            return Quantity(v)
        if n == "file_exists":
            return os.path.exists(self.file_path(e, args[0]))
        if n == "read_text":
            try:
                with open(self.file_path(e, args[0]), encoding="utf-8-sig") as fh:
                    return fh.read()
            except OSError as err:
                self.fail(e, "DataError", f"cannot read {args[0]}: {err.strerror}")
        if n == "to_json":
            return json.dumps(S.to_plain(args[0]), ensure_ascii=False)
        if n == "sha256":
            return hashlib.sha256(args[0].encode("utf-8")).hexdigest()
        if n == "date":
            try:
                return _date.fromisoformat(args[0].strip())
            except ValueError:
                self.fail(e, "DataError", f"'{args[0]}' is not a date: write YYYY-MM-DD")
        if n == "today":
            return self.today()
        if n in ("age_years", "age_months", "age_days"):
            born = args[0]
            on = args[1] if len(args) > 1 else self.eval(e.kwargs["on"], env) if "on" in e.kwargs else self.today()
            if on < born:
                self.fail(e, "DataError", f"date of birth {born} is after {on}")
            if n == "age_days":
                return Quantity(float((on - born).days))
            months = (on.year - born.year) * 12 + (on.month - born.month) - (1 if on.day < born.day else 0)
            return Quantity(float(months if n == "age_months" else months // 12))
        if n in ("write_text", "append_text", "write_json"):
            content = json.dumps(S.to_plain(args[1]), indent=2, ensure_ascii=False) + "\n" \
                if n == "write_json" else args[1]
            try:
                with open(self.file_path(e, args[0], write=True), "a" if n == "append_text" else "w", encoding="utf-8") as fh:
                    fh.write(content)
            except OSError as err:
                self.fail(e, "DataError", f"cannot write {args[0]}: {err.strerror}")
            self.record("file_write", {"file": args[0], "line": e.line})
            return None
        raise AssertionError(n)

    def v17(self, n, e: A.Call, env, args):
        """format, random, log, http and HL7 (v1.7)."""
        kw = {k: self.eval(a, env) for k, a in e.kwargs.items()}
        if n == "format":
            q = args[0]
            d = kw.get("decimals")
            if d is None:
                return fmt(q)
            places = d.value if isinstance(d, Quantity) else d
            if places != int(places) or not 0 <= places <= 10:
                self.fail(e, "DataError", f"decimals: must be a whole number from 0 to 10, got {fmt(d)}")
            num = f"{round_half_up(q.value, int(places)):.{int(places)}f}"
            u = format_units(q.units)
            return f"{num} {u}" if u else num
        if n == "random_seed":
            self.rng.seed(args[0].value)
            self.record("random_seed", {"seed": args[0].value, "line": e.line})
            return None
        if n == "random_int":
            lo, hi = args[0].value, args[1].value
            if lo != int(lo) or hi != int(hi) or lo > hi:
                self.fail(e, "DataError", f"random_int() needs whole numbers with low <= high, got {fmt(args[0])}, {fmt(args[1])}")
            v = self.rng.randint(int(lo), int(hi))
            self.record("random", {"call": "random_int", "result": v, "line": e.line})
            return Quantity(float(v))
        if n == "shuffle":
            out = list(args[0])
            self.rng.shuffle(out)
            self.record("random", {"call": "shuffle", "size": len(out), "line": e.line})
            return out
        if n == "log":
            level = kw.get("level", "info")
            self.logs.append({"level": level, "message": args[0], "line": e.line})
            self.record("log", {"level": level, "message": args[0], "line": e.line})
            import sys
            print(f"[{level.upper()}] {args[0]}", file=sys.stderr)
            return None
        if n in ("http_get", "http_post"):
            return self.http(n, e, args[0], kw)
        from . import hl7
        if n == "hl7_field":
            try:
                return hl7.field(args[0], args[1])
            except ValueError as err:
                self.fail(e, "DataError", str(err))
        if n == "hl7_segments":
            return hl7.segments_named(args[0], args[1])
        raise AssertionError(n)

    def http(self, n, e, url, kw):
        if self.sandbox is not None:
            self.fail(e, "DataError", f"the simulator does not call web services ({n}); press Run to call it for real")
        import urllib.error
        import urllib.request
        if not url.startswith(("http://", "https://")):
            self.fail(e, "DataError", f"'{url}' is not a web address: it must start with http:// or https://")
        headers = {"User-Agent": "Pulse/1.7"}
        for k, v in (kw.get("headers") or {}).items():
            headers[str(k)] = v if isinstance(v, str) else fmt(v)
        data = None
        if n == "http_post":
            data = kw["body"].encode("utf-8")
            headers.setdefault("Content-Type", "application/json" if kw["body"].lstrip()[:1] in "[{" else "text/plain")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        self.record("http", {"method": req.get_method(), "url": url.split("?")[0], "line": e.line})
        try:
            with urllib.request.urlopen(req, timeout=self.http_timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            self.fail(e, "DataError", f"{url} answered HTTP {err.code} {err.reason}")
        except (urllib.error.URLError, OSError) as err:
            reason = getattr(err, "reason", err)
            self.fail(e, "DataError", f"cannot reach {url}: {reason}")

    def builtin(self, n, e: A.Call, env):
        from .checker import STDLIB_FUNCS, DEPT_FUNCS
        if n in STDLIB_FUNCS:
            return self.stdlib(n, e, env)
        if n in DEPT_FUNCS or n == "find_by_id":
            return self.departments(n, e, env)
        from .checker import ALERT_FUNCS
        if n in ALERT_FUNCS:
            return self.alerts(n, e, env)
        if n == "extract":
            from . import nlp
            ci = self.syms.classes[e.kwargs["as"].name]
            text = self.eval(e.args[0], env)
            texts = {name: nlp.measurement(text, name) for name in ci.fields}
            obj = self.build_from_text(e, ci, texts, "note")
            self.record("extract", {"class": ci.name,
                                    "found": ", ".join(k for k, v in texts.items() if v is not None), "line": e.line})
            return obj
        if n == "find":
            ci = self.syms.classes[e.args[0].name]
            self.need_store(e, "find()")
            out = []
            for rid, data in self.store.find(ci.name):
                inst = self.new_instance(ci, {k: self.from_json(v) for k, v in data.items() if k in ci.fields})
                inst.ref = rid
                for fname, fi in ci.fields.items():       # fields added to the class since it was saved
                    if fname not in inst.fields:
                        if fi.decl.default is None:
                            self.fail(e, "DataError", f"{rid} has no '{fname}' (added to {ci.name} later?): give it a default")
                        inst.fields[fname] = self.coerce(self.eval(fi.decl.default, Env()), fi.type)
                out.append(inst)
            self.record("find", {"class": ci.name, "records": len(out), "line": e.line})
            return out
        if n in ("load", "load_fhir", "form"):        # first argument is a class name, not a value
            ci = self.syms.classes[e.args[0].name]
            if n == "load":
                return self.load_csv(e, ci, self.eval(e.kwargs["from"], env))
            if n == "load_fhir":
                return self.load_fhir(e, ci, self.eval(e.kwargs["from"], env))
            while True:
                try:
                    texts = self.ask_at(e, "form", {"class": ci.name, "fields": field_specs(ci)})
                except EOFError:
                    self.fail(e, "DataError", f"form {ci.name}: no more input")
                try:
                    obj = self.build_from_text(e, ci, texts, f"form {ci.name}")
                    break
                except PulseError as err:
                    if not getattr(self.ask, "retry", False) or err.diag.kind not in ("DataError", "PhysiologicalLimit"):
                        raise
                    self.out(f"  {err.diag.message}. Please try again.")
            self.record("form", {"class": ci.name, "line": e.line})
            return obj
        args = [self.eval(a, env) for a in e.args]
        kw = {k: self.eval(a, env) for k, a in e.kwargs.items()}
        if n == "print":
            self.out(" ".join(fmt(a) for a in args))
            return None
        if n == "text":
            return fmt(args[0])
        if n == "pseudonymize":
            return self.pseudonym(fmt(args[0]))
        if n == "declassify":
            self.record("declassify", {"reason": kw.get("reason", ""), "line": e.line})
            return args[0]
        if n == "records":
            if self.store is not None:
                self.fail(e, "DataError", "records() is already open")
            from .store import StoreError, is_postgres, open_store, safe_url
            base = os.path.dirname(getattr(e, "file", None) or "")
            pg = is_postgres(args[0])
            full = args[0] if pg or os.path.isabs(args[0]) else os.path.join(base, args[0])
            if self.sandbox is not None:
                # Simulator: a throwaway copy of a SQLite file, or an empty one for PostgreSQL
                import shutil
                copy = os.path.join(self.sandbox, "records.db")
                if not pg and os.path.isfile(full):
                    shutil.copyfile(full, copy)
                full, pg = copy, False
            passphrase = None
            if kw.get("encrypted"):
                passphrase = os.environ.get("PULSE_DB_KEY")
                if not passphrase:
                    self.fail(e, "DataError", "encrypted records need a passphrase in PULSE_DB_KEY",
                              "set it in this terminal, never in the code: export PULSE_DB_KEY='a long phrase only you know' "
                              "(Windows CMD: set PULSE_DB_KEY=..., PowerShell: $env:PULSE_DB_KEY=\"...\")")
            try:
                self.store = open_store(full, passphrase)
            except StoreError as err:
                self.fail(e, "DataError", str(err))
            self.store_path, self.store_key = full, passphrase
            self.reload_doses()
            self.record("records", {"file": safe_url(args[0]) if pg else os.path.basename(args[0]), "line": e.line})
            return None
        if n == "save":
            self.need_store(e, "save()")
            obj = args[0]
            if obj.deid:
                self.fail(e, "DataError", "save the full record, not a de-identified copy")
            if obj.ref is None:
                obj.ref = self.store.new_id(obj.cls.name)
            data = {k: self.to_json(v) for k, v in obj.fields.items()}
            version = self.store.save(obj.ref, obj.cls.name, data, self.who())
            self.record("save", {"record": obj.ref, "version": version, "line": e.line})
            return None
        if n == "given_doses":
            from datetime import timedelta
            target = args[0]
            lines = []
            for h in self.history:
                same = (h.get("ref") == target.ref) if (target.ref and h.get("ref")) else (h["patient"] == target.uid)
                if same:
                    when = (self.started_at + timedelta(seconds=h["time"])).strftime("%Y-%m-%d %H:%M UTC")
                    drug = h["source"].split(".")[-1].replace("propose_", "").replace("_", " ")
                    lines.append(f"{when}: {fmt(h['value'])} {drug}, signed off by {h.get('by') or 'unknown'}")
            return lines
        if n == "set":
            return PSet(args[0] if args else (), self.equal)
        if n == "queue":
            return PQueue()
        if n == "versions_of":
            self.need_store(e, "versions_of()")
            rec = args[0]
            if rec.ref is None:
                self.fail(e, "DataError", "this record has no id yet: save() it first")
            self.record("view", {"record": rec.ref, "line": e.line, "what": "versions"})
            return [f"version {v}, {at}" + (f", by {by}" if by else "") for v, at, by, _ in self.store.history(rec.ref)]
        if n == "id_of":
            if args[0].ref is None:
                self.fail(e, "DataError", "this record has no id yet: save() it first")
            return args[0].ref
        if n == "has_consent":
            return args[1] in (args[0].fields.get("consent") or [])
        if n == "choose":
            question, options = args
            if not options:
                self.fail(e, "DataError", "choose() needs at least one option")
            ans = self.ask_at(e, "choose", {"question": question, "options": list(options), "user": self.user})
            if ans not in options:
                self.fail(e, "DataError", f"'{ans}' is not one of the options")
            return ans
        if n == "pick":
            items = args[0]
            fname = kw["show"]
            if not items:
                self.fail(e, "DataError", "nothing to pick from: the list is empty")
            labels = [fmt(it.fields.get(fname)) for it in items]
            ans = self.ask_at(e, "pick", {"question": kw.get("question", "Choose one"), "options": labels,
                                    "user": self.user})
            try:
                i = int(ans)
                chosen = items[i]
            except (ValueError, IndexError, TypeError):
                self.fail(e, "DataError", f"'{ans}' is not one of the options")
            self.record("view", {"record": chosen.ref or chosen.cls.name, "field": fname, "line": e.line})
            return chosen
        if n == "mentions":
            from . import nlp
            return nlp.mentions(args[0], args[1])
        if n == "redact":
            from . import nlp
            text, counts = nlp.redact(args[0], kw.get("names"))
            self.record("redact", {"removed": ", ".join(f"{k}: {v}" for k, v in counts.items()) or "nothing",
                                   "line": e.line})
            return text
        if n == "same_patient":
            a, b = args
            if a.ref and b.ref:
                return a.ref == b.ref
            return a.uid == b.uid
        if n == "export_fhir":
            return self.export_fhir(e, kw["to"])
        if n == "panel":
            return self.panel(e, args[0], args[1:])
        if n == "resolve":
            p = args[0]
            if p.status != "conflict":
                self.fail(e, "SafetyCage", f"proposal from {p.source} has no open conflict (status '{p.status}')")
            p.status = "pending_signoff" if kw["accept"] else "rejected"
            self.record("resolve", {"source": p.source, "by": kw["by"], "accept": kw["accept"],
                                    "note": kw["note"], "line": e.line})
            return None
        if n == "signoff":
            p: Proposal = args[0]
            if p.status == "blocked":
                self.fail(e, "SafetyCage", f"cannot sign off a blocked proposal from {p.source}: "
                                           + "; ".join(p.violations))
            if p.status == "conflict":
                self.fail(e, "SafetyCage", f"proposal from {p.source} has an open conflict: "
                                           + "; ".join(p.conflicts),
                          "a clinician must settle it first with resolve(p, by:, accept:, note:)")
            if p.status == "rejected":
                self.fail(e, "SafetyCage", f"proposal from {p.source} was rejected by a clinician")
            roles = self.roles_for(p)
            role = kw.get("role")
            if "by" not in kw:                    # signoff(p): the person who is signed in signs
                if not self.user:
                    self.fail(e, "SafetyCage", "signoff(p) needs someone signed in",
                              'sign in (pulse app --staff, pulse serve --staff, pulse run --user) or write signoff(p, by: "...")')
                kw = {"by": self.user["name"]}
                role = self.user["role"]
            elif self.user and role and role != self.user["role"]:
                self.fail(e, "SafetyCage", f"{self.user['name']} is signed in as {self.user['role']}, "
                                           f"so cannot sign off as {role}")
            if roles and role not in roles:
                self.fail(e, "SafetyCage", f"proposal from {p.source} must be signed off by: {', '.join(roles)}"
                                           + (f" (not {role})" if role else ""))
            by = kw["by"] + (f" ({role})" if role else "")
            p.status, p.signed_by = "approved", by
            self.record("signoff", {"source": p.source, "by": by, "line": e.line})
            return None
        if n == "administer":
            p = args[0]
            if p.status == "administered":
                self.fail(e, "SafetyCage", f"this proposal from {p.source} was already administered",
                          "each dose needs its own proposal and sign-off")
            if not p.approved:
                self.fail(e, "SafetyCage", f"proposal from {p.source} is '{p.status}'; "
                                           "it needs clinician signoff() before it can be administered")
            p.status = "administered"
            who = self.patient_of(p)
            self.history.append({"source": p.source, "patient": who.uid if who else None, "value": p.value,
                                 "time": self.clock, "ref": who.ref if who else None,
                                 "anon": ("patient " + self.pseudonym(str(who.uid))) if who else None,
                                 "by": p.signed_by, "trace": p.trace})
            if self.store is not None:
                self.history[-1]["stored"] = True
                self.store.add_dose(p.source, who.ref if who else None, p.value.value if isinstance(p.value, Quantity) else 0,
                                    p.value.units if isinstance(p.value, Quantity) else {},
                                    self.started_at.timestamp() + self.clock, p.signed_by, p.trace)
            detail = {"source": p.source, "value": fmt(p.value), "line": e.line}
            if self.clock:
                detail["at"] = self.hours(self.clock)
            self.record("administer", detail)
            when = f" at {self.hours(self.clock)}" if self.clock else ""
            self.out(f"ADMINISTERED {fmt(p.value)} (signed off by {p.signed_by}){when}")
            return None
        if n == "now":
            return Quantity(self.clock / 3600, {"hours": 1})
        if n == "wait":
            if args[0].si() < 0:
                self.fail(e, "SafetyViolation", "wait() cannot go back in time")
            if args[0].si() == 0:
                return None
            self.clock += args[0].si()
            self.record("clock", {"waited": fmt(args[0]), "now": self.hours(self.clock), "line": e.line})
            return None
        if n == "doses_given":
            return Quantity(float(len(self.given(args[0], kw["within"]))))
        if n == "total_given":
            units = self.current[1]
            total = 0.0
            for h in self.given(args[0], kw["within"]):
                total += h["value"].convert(units).value
            return Quantity(total, dict(units))
        if n == "confirm":
            p = args[0]
            if p.status != "pending_signoff":
                self.out(f"Not sent for confirmation: proposal is '{p.status}'")
                return False
            roles = self.roles_for(p)
            if self.user:
                role = self.user["role"]
                if "role" in kw and kw["role"] != role and not roles:
                    roles = [kw["role"]]
            else:
                role = kw.get("role", roles[0] if roles else "Clinician")
            if roles and role not in roles:
                self.out(f"Needs sign-off by {' or '.join(roles)}; {self.who() or role} cannot approve it.")
                self.record("refused", {"source": p.source, "reason": f"role {role} may not sign off", "line": e.line})
                return False
            try:
                ans = self.ask_at(e, "confirm", {"role": role, "proposal": fmt(p), "value": fmt(p.value),
                                           "trace": p.trace or "", "user": self.user})
            except EOFError:
                self.fail(e, "SafetyCage", "confirm(): no answer was given, so nothing is approved")
            name = (self.user["name"] if self.user else (ans.get("name") or "")).strip()
            if not name:
                self.fail(e, "SafetyCage", "confirm() needs the name of the person deciding")
            if ans.get("approve"):
                p.status, p.signed_by = "approved", f"{name} ({role})"
                self.record("signoff", {"source": p.source, "by": p.signed_by, "line": e.line})
                return True
            p.status = "rejected"
            self.record("reject", {"source": p.source, "by": f"{name} ({role})",
                                   "note": ans.get("note", ""), "line": e.line})
            return False
        if n == "round":
            q: Quantity = args[0]
            dv = args[1].value if len(args) > 1 else 0
            if not (0 <= dv <= 15) or dv != int(dv):
                self.fail(e, "ArithmeticError", "round() keeps 0 to 15 decimal places")
            return Quantity(round_half_up(q.value, int(dv)), dict(q.units), q.tag)
        if n in ("floor", "ceil"):
            import math
            q = args[0]
            f = math.floor if n == "floor" else math.ceil
            return Quantity(float(f(q.value + (1e-9 if n == "floor" else -1e-9))), dict(q.units), q.tag)
        if n == "abs":
            q = args[0]
            return Quantity(abs(q.value), dict(q.units), q.tag)
        if n in ("min", "max"):
            best = args[0]
            for a in args[1:]:
                a2 = a.convert(best.units)
                if (a2.value < best.value) if n == "min" else (a2.value > best.value):
                    best = a2
            return best
        if n == "audit_log":
            for entry in self.audit:
                detail = ", ".join(f"{k}={v}" for k, v in entry.items() if k not in ("seq", "event", "prev", "hash"))
                self.out(f"  #{entry['seq']} {entry['event']}: {detail}  [{entry['hash'][:12]}]")
            return None
        if n == "verify_audit":
            return self.verify_audit()
        raise AssertionError(n)

    # ---- expressions ---------------------------------------------------
    @staticmethod
    def key(v):
        """Map keys: Text as-is, Numbers by value (dimensionless only)."""
        return v.value if isinstance(v, Quantity) else v

    @staticmethod
    def unkey(k):
        return Quantity(k) if isinstance(k, float) else k

    def equal(self, a, b) -> bool:
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            return abs(a.si() - b.si()) <= 1e-12 * max(abs(a.si()), abs(b.si()))
        return a == b

    def eval(self, e, env):
        if isinstance(e, A.Num):
            return Quantity(e.value, dict(e.units or {}))
        if isinstance(e, A.Str):
            return e.value
        if isinstance(e, A.Bool):
            return e.value
        if isinstance(e, A.NoneLit):
            return None
        if isinstance(e, A.Name):
            ev = getattr(e, "enum_value", None)
            if ev is not None:
                return EnumVal(*ev)
            try:
                return env.get(e.name)
            except KeyError:
                if e.name in self.consts:
                    return self.consts[e.name]
                if e.name in ("HIPAA_SAFE_HARBOR", "GDPR"):
                    return e.name
                self.fail(e, "NameError", f"'{e.name}' has no value here: it is not a variable")
        if isinstance(e, A.SelfRef):
            return env.get("self")
        if isinstance(e, A.ListLit):
            return [self.eval(x, env) for x in e.items]
        if isinstance(e, A.MapLit):
            return {self.key(self.eval(k, env)): self.eval(v, env) for k, v in e.entries}
        if isinstance(e, A.Interp):
            return "".join(p if isinstance(p, str) else fmt(self.eval(p, env)) for p in e.parts)
        if isinstance(e, A.Unary):
            v = self.eval(e.expr, env)
            if e.op == "not":
                return not v
            return Quantity(-v.value, dict(v.units), v.tag)
        if isinstance(e, A.Binary):
            return self.binary(e, env)
        if isinstance(e, A.Lambda):
            return Closure(e, env)
        if isinstance(e, A.Ternary):
            return self.eval(e.then if self.eval(e.cond, env) else e.els, env)
        if isinstance(e, A.UnitConv):
            q = self.eval(e.obj, env).convert(e.units)
            q.tag = None
            return q
        if isinstance(e, A.Member):
            if isinstance(e.obj, A.Name) and e.obj.name in self.syms.enums and not env.has(e.obj.name):
                return EnumVal(e.obj.name, e.name)
            obj = self.eval(e.obj, env)
            if isinstance(obj, _date):
                return Quantity(float(getattr(obj, e.name)))
            if isinstance(obj, Code):
                from .codes import describe
                return {"code": obj.code, "system": obj.system, "display": describe(obj)}[e.name]
            if isinstance(obj, Instance):
                return obj.fields[e.name]
            if isinstance(obj, ModelAnswer):
                return obj.value if e.name == "value" else obj.reason
            if isinstance(obj, Proposal):
                return {"value": obj.value, "trace": obj.trace, "status": obj.status,
                        "approved": obj.approved, "violations": list(obj.violations),
                        "conflicts": list(obj.conflicts), "reviews": list(obj.reviews)}[e.name]
            if e.name == "length":
                return Quantity(float(len(obj)))
            raise AssertionError(e.name)
        if isinstance(e, A.Index):
            lst = self.eval(e.obj, env)
            if isinstance(lst, dict):
                k = self.key(self.eval(e.index, env))
                if k not in lst:
                    self.fail(e, "KeyError", f"key {fmt(self.unkey(k))} is not in the map",
                              "check with .has(key) or use .get(key, default)")
                return lst[k]
            i = self.eval(e.index, env).value
            if i != int(i) or not (0 <= i < len(lst)):
                self.fail(e, "IndexError", f"index {fmt(Quantity(i))} out of range for list of length {len(lst)}")
            return lst[int(i)]
        if isinstance(e, A.Call):
            return self.eval_call(e, env)
        if isinstance(e, A.Consult):
            return self.consult(e, env)
        if isinstance(e, A.Match):
            return self.match(e, env)
        raise AssertionError(type(e))

    def compare(self, op: str, a, b) -> bool:
        b2 = b.convert(a.units)
        same = abs(a.value - b2.value) <= 1e-12 * max(abs(a.value), abs(b2.value))
        return {"<": a.value < b2.value and not same, "<=": a.value <= b2.value or same,
                ">": a.value > b2.value and not same, ">=": a.value >= b2.value or same}[op]

    def match(self, e: A.Match, env):
        v = self.eval(e.subject, env)
        for arm in e.arms:
            for p in arm.patterns:
                if p.kind == "value":
                    hit = self.equal(v, self.eval(p.value, env))
                elif p.kind == "cmp":
                    hit = self.compare(p.op, v, self.eval(p.value, env))
                else:
                    hit = self.compare(">=", v, self.eval(p.lo, env)) and \
                        self.compare("<" if p.open_hi else "<=", v, self.eval(p.hi, env))
                if hit:
                    return self.eval(arm.body, env)
        if e.default is not None:
            return self.eval(e.default, env)
        self.fail(e, "MissingCase", f"no arm of this match covers {fmt(v)}")

    def expect_for(self, t) -> Expect:
        if isinstance(t, InstT):
            ci = self.syms.classes[t.cls]
            return Expect("record", cls=ci.name, fields=[(n, self.expect_for(fi.type), fi.decl.default is not None)
                                                         for n, fi in ci.fields.items()])
        if isinstance(t, NumT):
            return Expect("quantity", dict(t.units)) if t.units else Expect("number")
        if isinstance(t, TextT):
            return Expect("text")
        return Expect("bool")

    def tool_spec(self, mi: MethodInfo, line: int) -> ToolSpec:
        params = [(pname, self.expect_for(ptype)) for pname, ptype in mi.params]
        sig = ", ".join(f"{pname}: {ptype}" for pname, ptype in mi.params)
        desc = (f"Pulse action {mi.name}({sig}) -> {mi.ret}. A deterministic rule from the program; "
                "quantities are given as a value and a unit.")

        def run(data: dict):
            frame = Env()
            shown = {}
            try:
                for pname, ex in params:
                    if pname not in data:
                        raise ModelError(f"missing '{pname}'")
                    raw = data[pname]
                    if ex.kind in ("quantity", "number"):
                        v, _ = to_pulse_value({"value": raw["value"] if isinstance(raw, dict) else raw,
                                               "unit": raw.get("unit") if isinstance(raw, dict) else None,
                                               "reason": "tool input"}, ex)
                    else:
                        v, _ = to_pulse_value({"value": raw, "reason": "tool input"}, ex)
                    frame.vars[pname] = v
                    shown[pname] = fmt(v)
                try:
                    self.exec_block(mi.decl.body, frame)
                    result = None
                except ReturnSignal as r:
                    result = self.coerce(r.value, mi.ret)
                text, is_error = fmt(result), False
            except (ModelError, PulseError, TypeError, AttributeError) as err:
                msg = err.diag.message if isinstance(err, PulseError) else str(err)
                text, is_error = f"error: {msg}", True
            self.record("tool", {"name": mi.name, "input": ", ".join(f"{k}: {v}" for k, v in shown.items()),
                                 "result": text, "line": line})
            return text, is_error

        return ToolSpec(mi.name, desc, params, run)

    def consult(self, e: A.Consult, env) -> ModelAnswer:
        prompt = self.eval(e.prompt, env)
        expect = self.expect_for(self.resolver.resolve(e.expect))
        tools = [self.tool_spec(self.syms.functions[tn.name], e.line) for tn in e.tools]
        try:
            if self.model is None:
                self.model = AnthropicProvider()
            raw = self.model.ask(prompt, expect, tools) if tools else self.model.ask(prompt, expect)
            value, reason = to_pulse_value(raw, expect)
        except ModelError as err:
            self.fail(e, "ModelError", str(err))
        if expect.kind == "record":
            ci = self.syms.classes[expect.cls]
            texts = {n: (None if v is None else fmt(v)) for n, v in value.items()}
            try:
                value = self.build_from_text(e, ci, texts, "model answer")
            except PulseError as err:
                if err.diag.kind == "DataError":
                    self.fail(e, "ModelError", err.diag.message)
                raise
        name = self.model.name()
        self.record("consult", {"model": name, "prompt": prompt, "answer": fmt(value),
                                "reason": reason, "line": e.line})
        return ModelAnswer(value, reason, name)

    def binary(self, e: A.Binary, env):
        op = e.op
        if op == "and":
            return bool(self.eval(e.left, env)) and bool(self.eval(e.right, env))
        if op == "or":
            return bool(self.eval(e.left, env)) or bool(self.eval(e.right, env))
        a, b = self.eval(e.left, env), self.eval(e.right, env)
        if op == "==":
            return self.equal(a, b)
        if op == "!=":
            return not self.equal(a, b)
        if isinstance(a, str) and isinstance(b, str) and op in ("<", "<=", ">", ">="):
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
        if isinstance(a, str) or isinstance(b, str):
            return (a if isinstance(a, str) else fmt(a)) + (b if isinstance(b, str) else fmt(b))
        if isinstance(a, _date) or isinstance(b, _date):
            from datetime import timedelta
            if isinstance(a, _date) and isinstance(b, _date):
                if op == "-":
                    return Quantity(float((a - b).days), {"days": 1})
                return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
            d, q = (a, b) if isinstance(a, _date) else (b, a)
            days = q.convert({"days": 1}).value
            if days != int(days):
                self.fail(e, "ArithmeticError", f"dates move in whole days, not {fmt(q)}")
            try:
                return d + timedelta(days=int(days)) if op == "+" else d - timedelta(days=int(days))
            except OverflowError:
                self.fail(e, "ArithmeticError", "date out of range")
        if op in ("+", "-", "%", "<", "<=", ">", ">="):
            b2 = b.convert(a.units)
            if op == "+":
                return Quantity(a.value + b2.value, dict(a.units), a.tag or b.tag)
            if op == "-":
                return Quantity(a.value - b2.value, dict(a.units), a.tag or b.tag)
            if op == "%":
                if b2.value == 0:
                    self.fail(e, "ArithmeticError", "remainder by zero")
                return Quantity(a.value % b2.value, dict(a.units), a.tag or b.tag)
            # unit conversion can leave tiny float errors (0.24 g -> 240.00000000000003 mg),
            # so values equal to ~12 significant digits count as equal.
            # The tolerance is relative, so very small values (probabilities of 1e-18) still compare.
            same = abs(a.value - b2.value) <= 1e-12 * max(abs(a.value), abs(b2.value))
            return {"<": a.value < b2.value and not same, "<=": a.value <= b2.value or same,
                    ">": a.value > b2.value and not same, ">=": a.value >= b2.value or same}[op]
        if op == "*":
            units, factor = combine(a.units, b.units, 1)
            return Quantity(a.value * b.value * factor, units)
        if op == "/":
            if b.value == 0:
                self.fail(e, "ArithmeticError", "division by zero")
            units, factor = combine(a.units, b.units, -1)
            return Quantity(a.value / b.value * factor, units)
        raise AssertionError(op)
