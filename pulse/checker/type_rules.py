"""Strict typing: what may be assigned to what (no silent coercion), shared types, type arguments, patterns, calls' arguments and constructors."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class TypeRules:
    def assignable(self, target: T, src: T) -> bool:
        if isinstance(target, AnyT) or isinstance(src, AnyT):
            return True
        if isinstance(target, NumT) and isinstance(src, NumT):
            if target.dims != src.dims:
                return False
            return target.tag is None or src.tag is None or target.tag == src.tag
        if isinstance(target, TextT) and isinstance(src, TextT):     # v2.20: IdT is a TextT
            ta, sa = getattr(target, "tag", None), getattr(src, "tag", None)
            return ta is None or sa is None or ta == sa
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
        if isinstance(target, IdT) and isinstance(src, IdT):
            self.err(node, "NominalTypeError", f"{what}: expected {target}, got {src}",
                     f"{src} and {target} are both text but identify different things")
            return
        if isinstance(target, InstT) and isinstance(src, InstT) and target.cls == src.cls:
            if target.deid and not src.deid:
                self.err(node, "PHILeak", f"{what}: expected {target}, got raw {src} containing PHI",
                         "call .deidentify() first")
                return
        self.err(node, "TypeError", f"{what}: expected {target}, got {src}")

    def unify(self, rtype, bt, node):
        if rtype is None or isinstance(rtype, AnyT):
            return bt
        if self.assignable(rtype, bt):
            return rtype
        if self.assignable(bt, rtype):
            return bt
        self.err(node, "TypeError", f"every arm of a match must give the same type: {rtype} and {bt}")
        return rtype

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
            from ..patterns import bad_message, pattern_problem
            why = pattern_problem(node.value)
            if why:
                self.err(node, "RegexError", bad_message(node.value, why))
                return
            try:
                _re.compile(node.value)
            except _re.error as err:
                self.err(node, "RegexError", f"'{node.value}' is not a valid pattern: {err.msg}",
                         "escape special characters with a backslash, e.g. \\. for a dot")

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
