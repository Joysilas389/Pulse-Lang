"""Export a checked program for the Rust engine (v2.0).

The Python front end (lexer, parser, checker) stays in charge of every compile-time
guarantee: units, PHI taint and the safety cage. Only a program that passed all of
them is exported. The export is plain JSON: every AST node becomes an object with
"t" (the node's class name), its fields, and the facts the checker worked out that
the engine needs at run time (resolved number types, enum values, unit hints).
"""
from __future__ import annotations

import dataclasses
import json

from . import ast as A
from .checker import Checker, METHOD_ALIASES
from .types import AnyT, BoolT, CodeT, DateT, EnumT, InstT, ListT, MapT, NumT, TextT
from .codes import NAMES
from .units import UNITS

FORMAT = 1


# Built-ins that reach outside the program; the Rust engine asks the Python host for them.
HOST_FUNCS = {"records", "save", "find", "find_by_id", "versions_of", "http_get", "http_post",
              "choose", "pick", "confirm", "form", "load_fhir", "export_fhir"}


class Exporter:
    def __init__(self, syms):
        self.syms = syms
        self.consults: list = []      # Consult nodes by id, for the host
        self.host = False             # does the program need the host bridge?
        self.resolver = Checker()
        self.resolver.syms = syms
        self.invariants = False

    def num_type(self, t):
        """A resolved number type as {"units": [[name, exp], ...], "tag": ...}, else None."""
        if isinstance(t, NumT):
            return {"units": [[n, e] for n, e in t.units.items()], "tag": t.tag}
        return None

    def desc(self, t):
        """A resolved type, for reading text and JSON at run time (load, from_json, read_json)."""
        d = self._desc(t)
        d["s"] = str(t)
        return d

    def _desc(self, t):
        if isinstance(t, NumT):
            return {"k": "num", "units": [[n, e] for n, e in t.units.items()], "tag": t.tag}
        if isinstance(t, TextT):
            return {"k": "text"}
        if isinstance(t, BoolT):
            return {"k": "bool"}
        if isinstance(t, DateT):
            return {"k": "date"}
        if isinstance(t, EnumT):
            return {"k": "enum", "name": t.name}
        if isinstance(t, CodeT):
            return {"k": "code", "system": t.system}
        if isinstance(t, ListT):
            return {"k": "list", "elem": self.desc(t.elem)}
        if isinstance(t, MapT):
            return {"k": "map", "key": self.desc(t.key), "value": self.desc(t.value)}
        if isinstance(t, InstT):
            return {"k": "inst", "cls": t.cls, "deid": t.deid}
        if isinstance(t, AnyT):
            return {"k": "any"}
        return {"k": "other", "name": str(t)}

    def typeref(self, tr):
        try:
            t = self.resolver.resolve(tr)
        except Exception:   # noqa: BLE001 - a type the engine never needs at run time
            return {"t": "Type", "name": str(tr), "num": None}
        return {"t": "Type", "name": str(tr), "num": self.num_type(t)}

    def node(self, n):
        if n is None or isinstance(n, (bool, int, float, str)):
            return n
        # v2.7: constructs the engine runs in their lowered form
        if isinstance(n, A.Retry):
            from .lowering import retry_statements
            return self.node(self._block(n, retry_statements(n)))
        if isinstance(n, A.Assign) and getattr(n, "check_invariant", False) and isinstance(n.target, A.Member):
            again = A.ExprStmt(n.line, n.col, A.Call(n.line, n.col, A.Member(n.line, n.col, n.target.obj, "__invariant"), [], {}))
            plain = A.Assign(n.line, n.col, n.target, n.expr)
            for x in (again, plain):
                if getattr(n, "file", None):
                    x.file = n.file
            return self.node(self._block(n, [plain, again]))
        if isinstance(n, (list, tuple)):
            return [self.node(x) for x in n]
        if isinstance(n, dict):
            return {str(k): self.node(v) for k, v in n.items()}
        if isinstance(n, A.TypeRef):
            return self.typeref(n)
        if not dataclasses.is_dataclass(n):
            return str(n)
        out = {"t": type(n).__name__}
        for f in dataclasses.fields(n):
            if f.name == "doc":
                continue
            out[f.name] = self.node(getattr(n, f.name))
        if isinstance(n, A.Num) and n.units:
            out["units"] = [[u, e] for u, e in n.units.items()]
        if isinstance(n, A.UnitConv):
            out["units"] = [[u, e] for u, e in n.units.items()]
        if isinstance(n, A.MapLit):
            out["entries"] = [[self.node(k), self.node(v)] for k, v in n.entries]
        if isinstance(n, A.Switch):
            out["cases"] = [[self.node(labels), self.node(body)] for labels, body in n.cases]
        if isinstance(n, A.Lambda):
            out["params"] = [p[0] for p in n.params]
        if isinstance(n, A.Consult):
            out["id"] = len(self.consults)
            self.consults.append(n)
            self.host = True
        if isinstance(n, A.Call):
            if isinstance(n.func, A.Name) and n.func.name in HOST_FUNCS:
                self.host = True
            out["kwargs"] = [[k, self.node(v)] for k, v in n.kwargs.items()]
            hint = getattr(n, "unit_hint", None)
            if hint:
                out["unit_hint"] = [[u, e] for u, e in hint.items()]
            if isinstance(n.func, A.Member):
                out["method"] = METHOD_ALIASES.get(n.func.name, n.func.name)
            if isinstance(n.func, A.Name) and n.func.name in ("from_json", "read_json") and "as" in n.kwargs:
                try:
                    out["as_type"] = self.desc(self.resolver.type_arg(n.kwargs["as"], n.func.name))
                except Exception:   # noqa: BLE001
                    pass
        ev = getattr(n, "enum_value", None)
        if ev is not None:
            out["enum_value"] = list(ev)
        f = getattr(n, "file", None)
        if f:
            out["file"] = f
        return out

    @staticmethod
    def uses_consult(body) -> bool:
        found = False

        def walk(n):
            nonlocal found
            if found:
                return
            if isinstance(n, A.Consult):
                found = True
            elif isinstance(n, list):
                for x in n:
                    walk(x)
            elif isinstance(n, A.Node):
                for v in vars(n).values():
                    if isinstance(v, (list, A.Node)):
                        walk(v)
        walk(body)
        return found

    @staticmethod
    def _block(at, stmts):
        b = A.If(at.line, at.col, A.Bool(at.line, at.col, True), list(stmts), None)
        if getattr(at, "file", None):
            b.file = at.file
        return b

    def method(self, mi):
        body = mi.decl.body
        decl = mi.decl
        post = []
        if self.invariants and mi.owner in self.syms.classes and not decl.private:
            post = [A.ExprStmt(decl.line, decl.col, A.Call(decl.line, decl.col, A.Member(
                decl.line, decl.col, A.SelfRef(decl.line, decl.col), "__invariant"), [], {}))]
        if decl.requires or decl.ensures or post:
            from .lowering import with_contracts
            where = f"{mi.owner}.{mi.name}" if mi.owner else mi.name
            body = with_contracts(body, decl.requires, decl.ensures, where, decl.ret, post)
        return {"name": mi.name, "owner": mi.owner,
                "params": [{"name": pname, "num": self.num_type(ptype), "default": self.node(p.default)}
                           for (pname, ptype), p in zip(mi.params, mi.decl.params)],
                "ret": self.num_type(mi.ret),
                "body": self.node(body), "line": mi.decl.line,
                "file": getattr(mi.decl, "file", None)}

    def invariant_method(self, cname):
        """__invariant(): checks every invariant of the class (and its parents)."""
        from .lowering import contract_check
        invs = self.resolver.class_invariants(cname)
        decl = self.syms.classes[cname].decl
        return {"name": "__invariant", "owner": cname, "params": [], "ret": None,
                "body": self.node([contract_check(c, cname) for c in invs]), "line": decl.line,
                "file": getattr(decl, "file", None)}

    def program(self, prog) -> dict:
        s = self.syms
        self.invariants = any(ci.decl.invariants for ci in s.classes.values())
        classes = {}
        for name, ci in s.classes.items():
            classes[name] = {
                "parent": ci.parent,
                "fields": [{"name": fn, "confidential": fi.confidential, "num": self.num_type(fi.type),
                            "type": self.desc(fi.type),
                            "default": self.node(fi.decl.default),
                            "lo": self.node(fi.decl.limit_lo), "hi": self.node(fi.decl.limit_hi)}
                           for fn, fi in ci.fields.items()],
                "methods": {mn: self.method(mi) for mn, mi in ci.methods.items()},
            }
            if self.invariants:
                classes[name]["methods"]["__invariant"] = self.invariant_method(name)
                classes[name]["invariant"] = bool(self.resolver.class_invariants(name))
        all_methods = [(an, mn, mi) for an, ai in s.agents.items() for mn, mi in ai.methods.items()]

        def cons(c, by_method):
            return {"name": c.name, "param": c.param, "num": self.num_type(c.type),
                    "context": [n for n, _ in c.context], "body": self.node(c.decl.body),
                    "bindings": by_method(c)}
        agents = {}
        for an, ai in s.agents.items():
            methods = {}
            for mn, mi in ai.methods.items():
                m = self.method(mi)
                m["consult"] = self.uses_consult(mi.decl.body)
                methods[mn] = m
            agents[an] = {
                "methods": methods,
                "constraints": [cons(c, lambda c, ai=ai: {mn: self.resolver.constraint_binding(c, mi)
                                                          for mn, mi in ai.methods.items()})
                                for c in ai.constraints],
                "reviews": [cons(r, lambda r: {f"{a}.{mn}": self.resolver.constraint_binding(r, mi)
                                               for a, mn, mi in all_methods})
                            for r in ai.reviews],
                "signoff_roles": list(ai.decl.signoff_roles),
            }
        consts, main, unsupported = [], [], []
        for item in prog.items:
            if isinstance(item, A.Let) and item.const:
                consts.append(self.node(item))
            elif isinstance(item, (A.ClassDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport,
                                   A.EnumDecl, A.TestDecl, A.ProtocolDecl, A.UnitDecl)):
                continue
            elif isinstance(item, (A.AgentDecl, A.DepartmentDecl, A.OnDecl)):
                continue
            elif isinstance(item, A.ConstraintDecl):
                unsupported.append(type(item).__name__)
            else:
                main.append(self.node(item))
        return {
            "format": FORMAT,
            "units": {n: [scale, dims] for n, (scale, dims) in UNITS.items()},
            "classes": classes,
            "functions": {n: self.method(mi) for n, mi in s.functions.items()},
            "enums": {n: list(et.values) for n, et in s.enums.items()},
            "nominals": {n: self.num_type(t) for n, t in s.nominals.items()},
            "consts": consts,
            "main": main,
            "tests": [{"name": t.name, "body": self.node(t.body), "line": t.line} for t in s.tests],
            "unsupported": unsupported,
            "agents": agents,
            "handlers": {ev: [{"params": [p.name for p in h.params], "cond": self.node(h.cond),
                               "body": self.node(h.body)} for h in hs]
                         for ev, hs in s.handlers.items()},
            "departments": {dn: list(d.roles) for dn, d in s.departments.items()},
            "codes": {sysname: dict(table) for sysname, table in NAMES.items()},
        }


def export(prog, syms, user: dict | None = None, info: dict | None = None) -> str:
    """The program as one line of JSON. `info`, if given, receives "consults" (the Consult
    nodes by id) and "host" (whether the program needs the host bridge)."""
    ex = Exporter(syms)
    data = ex.program(prog)
    data["user"] = user
    data["host"] = ex.host
    if info is not None:
        info["consults"], info["host"] = ex.consults, ex.host
    return json.dumps(data, separators=(",", ":"))
