"""The checker's state and driver: diagnostics, scopes, and the top-level check()."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class CoreRules:
    def __init__(self) -> None:
        self.diags: list[Diagnostic] = []
        self.syms = Symbols()
        self.scopes: list[dict[str, Var]] = []
        self.ctx = Ctx()
        self.summaries: dict = {}
        self.summary_stack: set = set()
        self.in_progress: set = set()
        self.analysis_stack: list = []     # methods being analysed, outermost first
        self.dependents: dict = {}         # id(method) -> methods that used its provisional result
        self.conf_reads: set = set()       # id() of member reads of confidential fields (for declassify)

    # ---- diagnostics ----------------------------------------------------
    def err(self, node, kind: str, msg: str, hint: str | None = None) -> None:
        self.diags.append(Diagnostic(kind, msg, node.line, node.col, hint, file=getattr(node, "file", None)))

    def warn(self, node, kind: str, msg: str, hint: str | None = None) -> None:
        self.diags.append(Diagnostic(kind, msg, node.line, node.col, hint, "warning",
                                     file=getattr(node, "file", None)))

    def visible_names(self) -> list:
        names = [n for sc in self.scopes for n in sc]
        names += list(self.syms.classes) + list(self.syms.agents) + list(self.syms.nominals)
        names += list(self.syms.functions) + list(BUILTINS) + list(CONSTANTS)
        return names

    # ---- entry point -----------------------------------------------------
    def check(self, prog: A.Program) -> tuple[list[Diagnostic], Symbols]:
        self.collect(prog)
        self.scopes = [{}]
        for d in self.syms.departments.values():
            for a in d.agents:
                if a.value not in self.syms.agents:
                    self.err(a, "NameError", f"department {d.name} lists unknown agent '{a.value}'",
                             did_you_mean(a.value, self.syms.agents))
        self.global_consts = {}
        self.global_const_values = {}
        for item in prog.items:                 # top-level constants are visible everywhere
            if isinstance(item, A.Let) and item.const:
                self.s_Let(item)
                self.global_consts[item.name] = self.scopes[0].pop(item.name)
                q = self.const_value(item.expr)
                if q is not None:
                    self.global_const_values[item.name] = q
        self.scopes = [{}]
        # class methods first so their taint summaries exist before use
        for ci in self.syms.classes.values():
            for m in ci.decl.methods:
                self.check_method(ci.methods[m.name], InstT(ci.name))
            self.check_invariants(ci)
            self.check_field_values(ci)
        for fn in self.syms.functions.values():
            self.check_method(fn, None)
            if fn.decl.api:
                self.check_api(fn)
        for ag in self.syms.agents.values():
            self.check_agent(ag)
            self.check_reviews(ag)
        for hs in self.syms.handlers.values():
            for h in hs:
                self.check_handler(h, hs[0])
        self.check_protocols()
        for item in prog.items:
            if not isinstance(item, (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport, A.EnumDecl, A.TestDecl, A.DepartmentDecl, A.OnDecl, A.ProtocolDecl, A.UnitDecl)) and not (isinstance(item, A.Let) and item.const):
                self.stmt(item)
        # for the Argon simulator: which top-level variables may be shown
        self.syms.top_vars = {n: (str(v.type), bool(v.taint)) for n, v in self.scopes[0].items()}
        for t in self.syms.tests:
            saved = self.scopes
            self.scopes = [{}]
            self.block(t.body)
            self.scopes = saved
        return self.diags, self.syms

    def check_field_values(self, ci) -> None:
        """A field's default and its limit bounds are expressions too: check their names,
        types and units like any other code."""
        saved = self.scopes
        self.scopes = [{}]
        try:
            for fi in ci.fields.values():
                fd = fi.decl
                if fd not in ci.decl.fields:
                    continue                      # inherited: checked with its own class
                if fd.default is not None:
                    dt, dtaint = self.expr(fd.default)
                    if not self.assignable(fi.type, dt):
                        self.mismatch(fd.default, fi.type, dt, f"default of '{fi.name}'")
                    if dtaint:
                        self.err(fd.default, "PHILeak", "a default value cannot contain confidential data")
                for bound in (fd.limit_lo, fd.limit_hi):
                    if bound is None:
                        continue
                    bt, _ = self.expr(bound)
                    if not self.assignable(fi.type, bt):
                        self.mismatch(bound, fi.type, bt, f"limit of '{fi.name}'")
        finally:
            self.scopes = saved

    # ---- scopes -------------------------------------------------------------
    def push(self) -> None:
        self.scopes.append({})

    def pop(self) -> None:
        self.scopes.pop()

    def declare(self, node, name: str, t: T, taint: bool) -> None:
        if name in self.scopes[-1]:
            self.err(node, "NameError", f"'{name}' is already declared in this scope")
        decl = (getattr(node, "file", None), getattr(node, "line", 0), getattr(node, "col", 0), name)
        self.scopes[-1][name] = Var(t, taint, decl=decl)
        self.syms.local_decls.append(decl)
        self.syms.decls.append((name, t, getattr(node, "line", 0), getattr(node, "file", None)))
        if taint:
            self.syms.tainted.add((name, getattr(node, "line", 0), getattr(node, "file", None)))

    def lookup(self, name: str, node=None) -> Var | None:
        v = None
        for s in reversed(self.scopes):
            if name in s:
                v = s[name]
                break
        if v is None:
            v = getattr(self, "global_consts", {}).get(name)
        if v is not None and node is not None and v.decl is not None:
            node.ref_decl = v.decl          # what this name refers to (go to definition, rename)
        return v

    def always_returns(self, body: list) -> bool:
        for s in body:
            if isinstance(s, A.Return):
                return True
            if isinstance(s, A.If) and s.els is not None:
                if self.always_returns(s.then) and self.always_returns(s.els):
                    return True
            if isinstance(s, A.Try):
                if s.final is not None and self.always_returns(s.final):
                    return True
                if self.always_returns(s.body) and (s.handler is None or self.always_returns(s.handler)):
                    return True
            if isinstance(s, A.Throw):
                return True
            if isinstance(s, A.Switch) and (s.default is not None or getattr(s, "exhaustive", False)):
                bodies = [b for _, b in s.cases] + ([s.default] if s.default is not None else [])
                if all(self.always_returns(b) for b in bodies):
                    return True
        return False
