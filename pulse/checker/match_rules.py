"""match expressions: every enum value handled, and number bands proven to have no gaps and no overlaps (also used for a state machine's states)."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class MatchRules:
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

    def check_bands(self, e: A.Match, st, bands: list, all_const: bool) -> None:
        """Prove that number bands neither overlap nor leave gaps (v2.7)."""
        scale = 1.0
        if st.units:
            from ..units import scale_of
            scale = scale_of(st.units)
        unit = format_units(st.units) if st.units else ""

        def show(x):
            from ..units import _fmt_num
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
                shown = show(both) if both != float("-inf") else "values below " + show(min(a[2], b[2]))
                self.err(b[4], "BandOverlap", f"{band(b)} overlaps {band(a)}: both match {shown}",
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
