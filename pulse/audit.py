"""pulse audit: one compliance and security report for a program.

It lists what a reviewer (a data protection officer, an auditor, a clinical safety officer)
needs to see without reading the code: the confidential fields, every declassify() release
with its reason, the AI agents and the constraints that guard them, and the libraries in use
with a SHA-256 of each installed file so a change to a library shows up.
"""
from __future__ import annotations

import hashlib
import json
import os


def _where(node, path: str) -> str:
    f = getattr(node, "file", None) or path
    return f"{os.path.basename(f)}:{getattr(node, 'line', 0)}"


def _sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def libraries(folder: str) -> list:
    """(name, version, [(file, sha256)]) for each library installed in a project folder."""
    out = []
    mods = os.path.join(folder, "pulse_modules")
    if not os.path.isdir(mods):
        return out
    for name in sorted(os.listdir(mods)):
        lib = os.path.join(mods, name)
        man = os.path.join(lib, "pulse-lib.json")
        if not os.path.isfile(man):
            continue
        with open(man, encoding="utf-8") as fh:
            m = json.load(fh)
        files = [(f, _sha256(os.path.join(lib, f))) for f in m.get("files", [])
                 if f.endswith(".pulse") and os.path.isfile(os.path.join(lib, f))]
        out.append((name, m.get("version", "?"), files))
    return out


def report(prog, syms, path: str) -> str:
    lines = [f"# Pulse audit: {os.path.basename(path)}", ""]

    lines += ["## Confidential fields", ""]
    conf = [(ci.name, fi.name, fi.decl) for ci in syms.classes.values()
            for fi in ci.fields.values() if fi.confidential and fi.name in
            {f.name for f in ci.decl.fields} if hasattr(ci.decl, "fields")]
    if conf:
        for cls, name, decl in conf:
            lines.append(f"- {cls}.{name} ({_where(decl, path)})")
    else:
        lines.append("- none")
    lines.append("")

    lines += ["## Releases of confidential results (declassify)", ""]
    if syms.declassified:
        for f, line, col, reason in syms.declassified:
            lines.append(f"- {os.path.basename(f or path)}:{line}:{col}: \"{reason}\"")
    else:
        lines.append("- none: no confidential data leaves this program")
    lines.append("")

    lines += ["## AI agents and their constraints", ""]
    if syms.agents:
        for ag in syms.agents.values():
            cons = [getattr(c, "name", str(c)) for c in ag.constraints]
            revs = [getattr(c, "name", str(c)) for c in ag.reviews]
            lines.append(f"- {ag.name} ({_where(ag.decl, path)}): constraints "
                         + (", ".join(cons) if cons else "NONE")
                         + (f"; reviews {', '.join(revs)}" if revs else ""))
    else:
        lines.append("- none")
    lines.append("")

    lines += ["## Libraries (SHA-256 of installed files)", ""]
    libs = libraries(os.path.dirname(os.path.abspath(path)))
    if libs:
        for name, ver, files in libs:
            lines.append(f"- {name} {ver}")
            for f, h in files:
                lines.append(f"    - {f} {h}")
    else:
        lines.append("- none installed")
    lines.append("")
    return "\n".join(lines)
