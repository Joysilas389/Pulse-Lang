"""Patient privacy (PHI taint): confidential data reaching outputs, AI or the network, declassify() gates, and FHIR field sources."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class PrivacyRules:
    def phi_type(self, t: T) -> bool:
        """Does a value of this type structurally carry PHI?"""
        if isinstance(t, InstT) and not t.deid:
            ci = self.syms.classes.get(t.cls)
            return bool(ci and ci.has_phi)
        if isinstance(t, ListT):
            return self.phi_type(t.elem)
        if isinstance(t, MapT):
            return self.phi_type(t.value)
        return False

    def check_secret_url(self, node, env_name: str) -> None:
        """A password written inside a web or database address is refused (SecretInCode)."""
        if not isinstance(node, A.Str):
            return
        import re as _re
        if _re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/@\s]*:[^/@\s]*@", node.value):
            self.err(node, "SecretInCode", "a password is written in this address",
                     f"remove it and set {env_name} in the terminal: anyone who can read the code could read it")

    def call_taint(self, call: A.Call, mi: MethodInfo, self_type: T | None, taints: list, what: str) -> bool:
        """Context-sensitive taint: re-verify the callee with the caller's argument taints.

        Any PHI leak inside the callee caused by a confidential argument is reported at the
        call site. Returns whether the call's result is tainted.
        """
        if mi.returns_taint is None and mi.owner in self.syms.classes:
            self.check_method(mi, InstT(mi.owner))
        elif mi.returns_taint is None and mi.owner == "":
            self.check_method(mi, None)
        if id(mi) in self.in_progress:      # a recursive call: record who relied on the guess
            for m in self.analysis_stack[self.analysis_stack.index(mi) + 1:] if mi in self.analysis_stack else []:
                self.dependents.setdefault(id(mi), []).append(m)
        base = bool(mi.returns_taint) if mi.returns_taint is not None else True
        if not any(taints):
            return base
        key = (mi.owner, mi.name, str(self_type), tuple(taints))
        if key in self.summary_stack:
            return True   # recursion: be conservative
        if key not in self.summaries:
            self.summary_stack.add(key)
            saved_diags = self.diags
            self.diags = []
            rt = self.analyze(mi, self_type, taints)
            leaks = [d for d in self.diags if d.kind == "PHILeak" and d.severity == "error"]
            self.diags = saved_diags
            self.summary_stack.discard(key)
            self.summaries[key] = (leaks, rt)
        leaks, rt = self.summaries[key]
        if leaks:
            d = leaks[0]
            self.err(call, "PHILeak", f"passing confidential data to {what} leaks it",
                     f"inside {what} ({d.file + ':' if d.file else 'line '}{d.line}): {d.message}")
        return base or rt

    def method_reads_phi(self, ci: ClassInfo, mi: MethodInfo) -> bool:
        conf = {f.name for f in ci.fields.values() if f.confidential}
        found = False

        def walk(n):
            nonlocal found
            if isinstance(n, A.Member) and isinstance(n.obj, A.SelfRef) and n.name in conf:
                found = True
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
            elif isinstance(n, dict):
                for x in n.values():
                    walk(x)

        walk(mi.decl.body)
        return found

    def raw_reads(self, node) -> list:
        """Confidential fields (or variables holding one as it is) used directly in an expression,
        not as inputs to a function: a function's result is a summary, its inputs stay inside."""
        raw = []

        def walk(n):
            if isinstance(n, A.Call):
                return
            if isinstance(n, A.Member) and id(n) in self.conf_reads:
                raw.append(n)
            if isinstance(n, A.Name):
                v = self.lookup(n.name)
                if v is not None and v.raw:
                    raw.append(n)
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
            elif isinstance(n, dict):
                for x in n.values():
                    walk(x)

        walk(node)
        return raw

    def declassify(self, e: A.Call, args, kw):
        """declassify(result, reason: "...") releases a clinical result worked out from confidential
        data. It never releases the confidential data itself, and every use is listed by pulse audit."""
        if len(args) != 1:
            self.err(e, "TypeError", "declassify() takes one value and a reason",
                     'fix: declassify(advice, reason: "efavirenz dose for the prescriber")')
            return ANY, False
        for k in kw:
            if k != "reason":
                self.err(e.kwargs[k], "TypeError", f"declassify() has no parameter '{k}'",
                         'fix: declassify(value, reason: "why this result may be shown")')
        reason = e.kwargs.get("reason")
        if not (isinstance(reason, A.Str) and reason.value.strip()):
            self.err(reason or e, "PHILeak", "declassify() needs a reason written as a text literal",
                     'fix: declassify(advice, reason: "efavirenz dose for the prescriber")')
        t, taint = args[0]
        arg = e.args[0]
        raw = self.raw_reads(arg)
        if raw:
            self.err(raw[0], "PHILeak", f"declassify() can't release the confidential value '{raw[0].name}' itself",
                     "declassify a result worked out from it, e.g. declassify(advice_for(drug, panel), reason: ...)")
        elif self.phi_type(t):
            self.err(arg, "PHILeak", f"declassify() can't release {t}: it has confidential fields",
                     "declassify one result, or use .deidentify() for the whole record")
        elif not taint:
            self.warn(arg, "PHILeak", "declassify() of a value that holds no confidential data",
                      "remove declassify(): nothing needs releasing")
        if raw or self.phi_type(t):
            return ANY, False          # already reported; don't repeat it at the caller
        entry = (getattr(e, "file", None), e.line, e.col, reason.value if isinstance(reason, A.Str) else "")
        if entry not in self.syms.declassified:
            self.syms.declassified.append(entry)
        return t, False

    def check_fhir_class(self, e, ci) -> None:
        for node, msg, hint in _fhir_problems(self, ci):
            self.err(e, "FhirError", msg, hint)
