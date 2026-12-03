"""Classes, protocols, methods, events, api functions and agents: collecting the program's declarations and checking each one."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class DeclarationsRules:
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
                if type(base) is TextT:          # v2.20: identifiers, type PatientId = Text;
                    self.syms.nominals[d.name] = IdT(d.name)
                    continue
                if not isinstance(base, NumT) or isinstance(base, AnyT):
                    self.err(d, "TypeError", f"nominal type '{d.name}' must be based on a unit or Text, "
                                             f"e.g. 'type {d.name} = mmHg' or 'type {d.name} = Text'")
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
        for u in ag.decl.uses:
            if u.name not in self.syms.functions:
                self.err(u, "NameError", f"tool '{u.name}' in 'uses' is not a top-level action",
                         did_you_mean(u.name, self.syms.functions))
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

    def s_ActionDecl(self, s) -> None:
        self.err(s, "SyntaxError", "functions are declared at the top level, not inside a block")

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
        ag = self.syms.agents.get(self.ctx.self_type.name) if isinstance(self.ctx.self_type, AgentT) else None
        for tn in e.tools:
            if ag is not None and tn.name not in {u.name for u in ag.decl.uses}:
                self.err(tn, "SafetyCage", f"agent '{ag.name}' does not declare the tool '{tn.name}'",
                         f"declare every tool the agent may give a model once, in the agent: uses {tn.name};")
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

    def s_EnumDecl(self, s) -> None:
        self.err(s, "SyntaxError", "enums are declared at the top level")
