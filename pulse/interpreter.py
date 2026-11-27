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
from .model import AnthropicProvider, Expect, ModelError, to_pulse_value
from .types import BoolT, TextT
from .units import Quantity, combine, dims_of


@dataclass
class Instance:
    cls: ClassInfo
    fields: dict
    deid: bool = False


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

    def set(self, name, value):
        e = self
        while e is not None:
            if name in e.vars:
                e.vars[name] = value
                return
            e = e.parent
        raise KeyError(name)


def fmt(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "none"
    if isinstance(v, Quantity):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(fmt(x) for x in v) + "]"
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
    def __init__(self, syms: Symbols, out=print, model=None):
        self.syms = syms
        self.model = model          # provider for consult(); created on first use
        self.out = out
        self.resolver = Checker()
        self.resolver.syms = syms
        self.audit: list[dict] = []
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
        if not (lo.si() <= value.si() <= hi.si()):
            self.fail(node, "PhysiologicalLimit",
                      f"{ci.name}.{fname} = {fmt(value)} is outside the allowed range {fmt(lo)} .. {fmt(hi)}")

    # ---- program -----------------------------------------------------
    def run(self, prog: A.Program) -> None:
        env = Env()
        for item in prog.items:
            if isinstance(item, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport)):
                continue
            self.exec(item, env)

    def exec_block(self, stmts, env) -> None:
        for s in stmts:
            self.exec(s, env)

    def exec(self, s, env) -> None:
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
        else:  # pragma: no cover
            raise AssertionError(type(s))

    # ---- calls -------------------------------------------------------
    def invoke(self, mi: MethodInfo, call: A.Call, env, self_val=None, bound: dict | None = None):
        args = [self.eval(a, env) for a in call.args]
        kwargs = {k: self.eval(a, env) for k, a in call.kwargs.items()}
        frame = Env()
        if self_val is not None:
            frame.vars["self"] = self_val
        for i, (pname, ptype) in enumerate(mi.params):
            v = args[i] if i < len(args) else kwargs[pname]
            frame.vars[pname] = self.coerce(v, ptype)
        if bound is not None:
            bound.update({pname: frame.vars[pname] for pname, _ in mi.params})
        try:
            self.exec_block(mi.decl.body, frame)
        except ReturnSignal as r:
            return self.coerce(r.value, mi.ret), r.trace
        return None, None

    def call_agent(self, agent: AgentObj, mi: MethodInfo, call: A.Call, env) -> Proposal:
        inputs: dict = {}
        value, trace = self.invoke(mi, call, env, agent, bound=inputs)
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
            try:
                self.exec_block(c.decl.body, frame)
                found = self.violations
            finally:
                self.violations = saved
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
        if isinstance(f, A.Member):
            obj = self.eval(f.obj, env)
            name = f.name
            if isinstance(obj, Instance):
                if name == "deidentify":
                    kept = {k: v for k, v in obj.fields.items() if not obj.cls.fields[k].confidential}
                    std = self.eval(e.kwargs["standard"], env) if "standard" in e.kwargs else "HIPAA_SAFE_HARBOR"
                    self.record("deidentify", {"object": obj.cls.name, "standard": std, "line": e.line})
                    return Instance(obj.cls, kept, deid=True)
                return self.invoke(obj.cls.methods[name], e, env, obj)[0]
            if isinstance(obj, AgentObj):
                return self.call_agent(obj, obj.info.methods[name], e, env)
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
                return Instance(ci, fields)
            if n in self.syms.agents:
                return AgentObj(self.syms.agents[n])
            if n in self.syms.nominals:
                return self.coerce(self.eval(e.args[0], env), self.syms.nominals[n])
            if n in self.syms.functions:
                return self.invoke(self.syms.functions[n], e, env)[0]
            return self.builtin(n, e, env)
        raise AssertionError(type(f))

    def builtin(self, n, e: A.Call, env):
        args = [self.eval(a, env) for a in e.args]
        kw = {k: self.eval(a, env) for k, a in e.kwargs.items()}
        if n == "print":
            self.out(" ".join(fmt(a) for a in args))
            return None
        if n == "text":
            return fmt(args[0])
        if n == "pseudonymize":
            digest = hmac.new(self.pseudo_key, fmt(args[0]).encode(), hashlib.sha256).hexdigest()
            return "anon-" + digest[:10]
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
            p.status, p.signed_by = "approved", kw["by"]
            self.record("signoff", {"source": p.source, "by": kw["by"], "line": e.line})
            return None
        if n == "administer":
            p = args[0]
            if not p.approved:
                self.fail(e, "SafetyCage", f"proposal from {p.source} is '{p.status}'; "
                                           "it needs clinician signoff() before it can be administered")
            self.record("administer", {"source": p.source, "value": fmt(p.value), "line": e.line})
            self.out(f"ADMINISTERED {fmt(p.value)} (signed off by {p.signed_by})")
            return None
        if n == "round":
            q: Quantity = args[0]
            digits = int(args[1].value) if len(args) > 1 else 0
            return Quantity(round(q.value, digits), dict(q.units), q.tag)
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
            return abs(a.si() - b.si()) <= 1e-12 * max(1.0, abs(a.si()))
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
            try:
                return env.get(e.name)
            except KeyError:
                if e.name in ("HIPAA_SAFE_HARBOR", "GDPR"):
                    return e.name
                raise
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
        if isinstance(e, A.UnitConv):
            q = self.eval(e.obj, env).convert(e.units)
            q.tag = None
            return q
        if isinstance(e, A.Member):
            obj = self.eval(e.obj, env)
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
        raise AssertionError(type(e))

    def consult(self, e: A.Consult, env) -> ModelAnswer:
        prompt = self.eval(e.prompt, env)
        t = self.resolver.resolve(e.expect)
        if isinstance(t, NumT):
            expect = Expect("quantity", dict(t.units)) if t.units else Expect("number")
        elif isinstance(t, TextT):
            expect = Expect("text")
        else:
            expect = Expect("bool")
        try:
            if self.model is None:
                self.model = AnthropicProvider()
            raw = self.model.ask(prompt, expect)
            value, reason = to_pulse_value(raw, expect)
        except ModelError as err:
            self.fail(e, "ModelError", str(err))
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
        if isinstance(a, str):
            return a + b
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
            return {"<": a.value < b2.value, "<=": a.value <= b2.value,
                    ">": a.value > b2.value, ">=": a.value >= b2.value}[op]
        if op == "*":
            units, factor = combine(a.units, b.units, 1)
            return Quantity(a.value * b.value * factor, units)
        if op == "/":
            if b.value == 0:
                self.fail(e, "ArithmeticError", "division by zero")
            units, factor = combine(a.units, b.units, -1)
            return Quantity(a.value / b.value * factor, units)
        raise AssertionError(op)
