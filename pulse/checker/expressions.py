"""Expressions: names, literals, text interpolation, lists and maps, members, indexing, lambdas, the ternary operator, self and super."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class ExpressionsRules:
    # ---- expressions ---------------------------------------------------------
    def expr(self, e) -> tuple[T, bool]:
        t, taint = getattr(self, "e_" + type(e).__name__)(e)
        # a value whose type structurally holds PHI (e.g. a Patient) is always tainted
        return t, taint or self.phi_type(t)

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
        if e.name in BUILTINS and getattr(e, "is_callee", False):
            return FuncT(e.name), False
        if e.name in BUILTINS:
            # a built-in used without brackets: it is not a value (and was never declared)
            self.err(e, "NameError", f"'{e.name}' is not defined: it is the name of a built-in function",
                     f"to call the function write {e.name}(...); for your own value, declare it first "
                     f"(var {e.name}_count = ...) or pick another name")
            return ANY, False
        self.err(e, "NameError", f"'{e.name}' is not defined", did_you_mean(e.name, self.visible_names()))
        return ANY, False

    def e_ListLit(self, e: A.ListLit):
        if not e.items:
            return ListT(ANY), False
        hint, self.list_hint = getattr(self, "list_hint", None), None    # only for this literal, not nested ones
        t0, taint = self.expr(e.items[0])
        rest = []
        for it in e.items[1:]:
            t, tt = self.expr(it)
            taint = taint or tt
            rest.append((it, t))
        # mixed objects: use the nearest parent class or protocol they all share
        if hint is not None and all(self.assignable(hint, t) for t in [t0] + [t for _, t in rest]):
            return ListT(hint), taint                  # the declared element type, e.g. a protocol
        elem = next((c for c in self.common_types(t0) if all(self.assignable(c, t) for _, t in rest)), t0)
        for it, t in rest:
            if not self.assignable(elem, t):
                self.mismatch(it, elem, t, "list element")
        return ListT(elem), taint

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
