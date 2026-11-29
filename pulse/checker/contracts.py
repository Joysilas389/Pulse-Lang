"""Contracts: requires / ensures, class invariants, assertions and fail."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class ContractsRules:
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
