"""Dimensional analysis: numbers with units, unit conversion, arithmetic and comparisons between quantities, your own units, constants and physiological limits."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class UnitRules:
    def s_UnitDecl(self, s) -> None:
        self.err(s, "SyntaxError", "units are declared at the top level")

    def named_const(self, node):
        """The value of a top-level 'const' written as a number, e.g. const LOW = 9 bpm."""
        if any(node.name in sc for sc in self.scopes):
            return None
        return getattr(self, "global_const_values", {}).get(node.name)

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

    def e_Num(self, e: A.Num):
        if e.units:
            clash = sorted(u for u in e.units if self.lookup(u) is not None)
            if clash:
                u = clash[0]
                self.err(e, "NameError", f"'{u}' is both a variable and a unit here, and Pulse reads it as the unit",
                         f"rename the variable (e.g. '{u}_value'), or write it in brackets: (500 mL) / {u}")
            return NumT(dims_of(e.units), dict(e.units)), False
        return NUMBER, False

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
            if isinstance(lt, IdT) and isinstance(rt, IdT) and lt.tag != rt.tag:
                self.err(e, "NominalTypeError", f"cannot compare {lt} and {rt}",
                         "they are both text but identify different things")
                return BOOL, taint
            if op in ("<", "<=", ">", ">=") and isinstance(lt, TextT) and isinstance(rt, TextT):
                return BOOL, taint            # alphabetical order, e.g. code ranges "A00" <= c < "C00"
            if op in ("==", "!=") and (self.assignable(lt, rt) or self.assignable(rt, lt)):
                return BOOL, taint
            if isinstance(lt, IdT) and isinstance(rt, IdT):
                self.err(e, "NominalTypeError", f"cannot compare {lt} and {rt}",
                         "they are both text but identify different things")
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
