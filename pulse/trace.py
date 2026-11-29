"""Traceability (v2.10): requirements, the code that satisfies them, the tests that verify them,
and the hazards they mitigate.

    requirement DOSE_CAP "A single dose is never above 1 g" risk high;
    hazard OVERDOSE "Liver damage from too much paracetamol" severity critical mitigated by DOSE_CAP;
    function dose(kg w): mg satisfies DOSE_CAP { ... }
    test "the cap holds for adults" verifies DOSE_CAP { ... }

Checked before anything runs, like every other Pulse rule:
  * every requirement is satisfied by some function, method or class, and verified by a test;
  * every hazard is mitigated by at least one requirement;
  * every name used after satisfies / verifies / mitigated by is a declared requirement.

`pulse trace FILE` runs the tests and prints the traceability matrix (and writes it as
Markdown with --md), the evidence standards such as IEC 62304 ask for.
"""
from __future__ import annotations

import datetime
import os
from dataclasses import dataclass, field

from . import ast as A
from .errors import Diagnostic, did_you_mean

RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


@dataclass
class Link:
    kind: str            # "function", "method", "class", "api function", "agent function"
    name: str            # e.g. "dose" or "Child.check"
    line: int
    file: str | None


@dataclass
class Trace:
    requirements: dict = field(default_factory=dict)    # name -> RequirementDecl
    hazards: dict = field(default_factory=dict)         # name -> HazardDecl
    satisfied: dict = field(default_factory=dict)       # requirement -> [Link]
    verified: dict = field(default_factory=dict)        # requirement -> [TestDecl]

    def __bool__(self) -> bool:
        return bool(self.requirements or self.hazards)


def split(items: list) -> tuple:
    """Take requirement and hazard declarations out of the program (nothing else needs to see
    them: they never run). Returns (other items, the declarations)."""
    rest, decls = [], []
    for it in items:
        (decls if isinstance(it, (A.RequirementDecl, A.HazardDecl)) else rest).append(it)
    return rest, decls


def _err(diags, node_or_pos, kind, msg, hint=None, file=None):
    if isinstance(node_or_pos, tuple):
        line, col = node_or_pos
    else:
        line, col = node_or_pos.line, node_or_pos.col
        file = file or getattr(node_or_pos, "file", None)
    diags.append(Diagnostic(kind, msg, line, col, hint, file=file))


def _owners(items: list):
    """Every declaration that can carry `satisfies`, with how to name it."""
    for it in items:
        if isinstance(it, A.ActionDecl):
            yield it, ("api function" if it.api else "function"), it.name
        elif isinstance(it, A.ClassDecl) and not getattr(it, "generated", False):
            yield it, ("machine" if it.machine is not None else "class"), it.name
            for m in it.methods:
                yield m, "method", f"{it.name}.{m.name}"
        elif isinstance(it, A.AgentDecl):
            for m in it.methods:
                yield m, "agent function", f"{it.name}.{m.name}"


def check(decls: list, items: list) -> tuple:
    """Check the links. Returns (Trace, diagnostics)."""
    tr, diags = Trace(), []
    for d in decls:
        table = tr.requirements if isinstance(d, A.RequirementDecl) else tr.hazards
        other = tr.hazards if isinstance(d, A.RequirementDecl) else tr.requirements
        if d.name in table or d.name in other:
            _err(diags, d, "NameError", f"'{d.name}' is declared twice", "give each requirement and hazard its own name")
            continue
        table[d.name] = d
    known = tr.requirements

    def resolve(name, line, col, node, where):
        if name in known:
            return True
        if name in tr.hazards:
            _err(diags, (line, col), "NameError", f"'{name}' is a hazard, not a requirement",
                 f"{where} names requirements; the hazard lists them with 'mitigated by'", getattr(node, "file", None))
        else:
            hint = did_you_mean(name, known) or (f'declare it: requirement {name} "what must be true";')
            _err(diags, (line, col), "NameError", f"unknown requirement '{name}'", hint, getattr(node, "file", None))
        return False

    for node, kind, label in _owners(items):
        for name, line, col in getattr(node, "satisfies", []) or []:
            if resolve(name, line, col, node, "satisfies"):
                tr.satisfied.setdefault(name, []).append(Link(kind, label, node.line, getattr(node, "file", None)))
    for it in items:
        if isinstance(it, A.TestDecl):
            for name, line, col in getattr(it, "verifies", []) or []:
                if resolve(name, line, col, it, "verifies"):
                    tr.verified.setdefault(name, []).append(it)
    for name, r in tr.requirements.items():
        if not tr.satisfied.get(name):
            _err(diags, r, "TraceError", f"requirement {name} is not implemented: nothing says 'satisfies {name}'",
                 f"add 'satisfies {name}' to the function, method, class or machine that does it")
        if not tr.verified.get(name):
            _err(diags, r, "TraceError", f"requirement {name} has no test: no test says 'verifies {name}'",
                 f'add a test that checks it: test "..." verifies {name} {{ assert ...; }}')
    for name, h in tr.hazards.items():
        if not h.mitigations:
            _err(diags, h, "TraceError", f"hazard {name} has no mitigation",
                 f"name the requirements that control it: mitigated by REQUIREMENT, ...")
        for m, line, col in h.mitigations:
            resolve(m, line, col, h, "mitigated by")
        if h.severity == "critical":
            real = [m for m, _, _ in h.mitigations if m in known]
            weak = [m for m in real if known[m].risk == "low"]
            if weak and len(weak) == len(real):
                _err(diags, h, "TraceError",
                     f"critical hazard {name} is mitigated only by low-risk requirements ({', '.join(weak)})",
                     "a requirement that controls a critical hazard is not low risk: mark it risk high")
    return tr, diags


# ---- the report ---------------------------------------------------------------------------
def _where(link: Link) -> str:
    return f"{link.kind} {link.name} (line {link.line}" + (f", {os.path.basename(link.file)}" if link.file else "") + ")"


def rows(tr: Trace, results: dict) -> list:
    """One row per requirement: name, risk, text, implemented by, tests with results, status."""
    out = []
    for name in sorted(tr.requirements, key=lambda n: (-RISK_ORDER[tr.requirements[n].risk], n)):
        r = tr.requirements[name]
        tests = [(t.name, results.get(id(t))) for t in tr.verified.get(name, [])]
        ok = bool(tests) and bool(tr.satisfied.get(name)) and all(res == "passed" for _, res in tests)
        out.append({"name": name, "risk": r.risk, "text": r.text, "source": r.source,
                    "by": [_where(x) for x in tr.satisfied.get(name, [])],
                    "tests": tests, "status": "verified" if ok else "NOT VERIFIED"})
    return out


def hazard_rows(tr: Trace, req_rows: list) -> list:
    status = {r["name"]: r["status"] for r in req_rows}
    order = {"critical": 0, "serious": 1, "minor": 2}
    out = []
    for name in sorted(tr.hazards, key=lambda n: (order[tr.hazards[n].severity], n)):
        h = tr.hazards[name]
        mits = [m for m, _, _ in h.mitigations]
        ok = bool(mits) and all(status.get(m) == "verified" for m in mits)
        out.append({"name": name, "severity": h.severity, "text": h.text, "mitigations": mits,
                    "status": "controlled" if ok else "NOT CONTROLLED"})
    return out


def text_report(file: str, req_rows: list, haz_rows: list) -> str:
    lines = [f"Traceability for {file}", ""]
    lines.append(f"Requirements ({len(req_rows)})")
    for r in req_rows:
        lines.append(f"  {r['name']}  [{r['risk']} risk]  {r['status']}")
        lines.append(f"      {r['text']}" + (f"  (source: {r['source']})" if r["source"] else ""))
        for b in r["by"]:
            lines.append(f"      satisfied by {b}")
        for t, res in r["tests"]:
            lines.append(f"      verified by test \"{t}\": {res or 'not run'}")
    if haz_rows:
        lines += ["", f"Hazards ({len(haz_rows)})"]
        for h in haz_rows:
            lines.append(f"  {h['name']}  [{h['severity']}]  {h['status']}")
            lines.append(f"      {h['text']}")
            lines.append(f"      mitigated by {', '.join(h['mitigations']) or 'nothing'}")
    bad = sum(r["status"] != "verified" for r in req_rows) + sum(h["status"] != "controlled" for h in haz_rows)
    lines += ["", "All requirements verified and all hazards controlled." if not bad
              else f"{bad} item(s) need attention."]
    return "\n".join(lines)


def _md(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def markdown_report(file: str, req_rows: list, haz_rows: list, version: str) -> str:
    when = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    out = [f"# Traceability matrix: {os.path.basename(file)}", "",
           f"Made by `pulse trace` (Pulse {version}) on {when}. Each requirement lists the code that satisfies it "
           "and the tests that verify it; the test results are from this run.", "",
           "## Requirements", "",
           "| Requirement | Risk | What must be true | Satisfied by | Verified by | Status |",
           "| :--- | :--- | :--- | :--- | :--- | :--- |"]
    for r in req_rows:
        what = _md(r["text"]) + (f" (source: {_md(r['source'])})" if r["source"] else "")
        tests = "<br>".join(f"\"{_md(t)}\": {res or 'not run'}" for t, res in r["tests"]) or "none"
        out.append(f"| {r['name']} | {r['risk']} | {what} | {'<br>'.join(_md(b) for b in r['by']) or 'none'} | "
                   f"{tests} | {r['status']} |")
    if haz_rows:
        out += ["", "## Hazards", "", "| Hazard | Severity | Harm | Mitigated by | Status |",
                "| :--- | :--- | :--- | :--- | :--- |"]
        for h in haz_rows:
            out.append(f"| {h['name']} | {h['severity']} | {_md(h['text'])} | {', '.join(h['mitigations'])} | "
                       f"{h['status']} |")
    return "\n".join(out) + "\n"
