"""Statements: variables, assignment, loops, if / switch, try, return, retry."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class StatementsRules:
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
        hint = None
        if s.type is not None and isinstance(s.expr, A.ListLit):
            want = self.resolve(s.type)     # List<Protocol> = [objects of classes that follow it]
            hint = want.elem if isinstance(want, ListT) else None
        self.list_hint = hint
        try:
            t, taint = self.expr(s.expr)
        finally:
            self.list_hint = None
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

    def s_ExprStmt(self, s: A.ExprStmt) -> None:
        self.expr(s.expr)
        if not isinstance(s.expr, A.Call):
            self.warn(s, "Unused", "expression result is not used")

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
