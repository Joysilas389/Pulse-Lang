"""pulse audit: one compliance and security report for a program.

It lists what a reviewer (a data protection officer, an auditor, a clinical safety officer)
needs to see without reading the code: the confidential fields, every declassify() release
with its reason, the AI agents and the constraints that guard them, what each function may do
beyond computing (its effects, v2.20), and the libraries in use with a SHA-256 of each
installed file so a change to a library shows up.
"""
from __future__ import annotations

import hashlib
import json
import os

from . import ast as A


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
                         + (f"; reviews {', '.join(revs)}" if revs else "")
                         + (f"; tools it may give a model: {', '.join(u.name for u in ag.decl.uses)}"
                            if ag.decl.uses else "; no tools"))
    else:
        lines.append("- none")
    lines.append("")

    lines += ["## Effects of each function", ""]
    effects = function_effects(prog)
    shown = {k: v for k, v in effects.items() if v}
    if shown:
        for name in sorted(shown):
            lines.append(f"- {name}: {', '.join(sorted(shown[name]))}")
    else:
        lines.append("- none: every function only computes")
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


# ---- effects (v2.20) --------------------------------------------------------------------------
EFFECTS = {
    "reads records": {"load", "load_fhir", "records", "find", "find_by_id", "form", "read_text",
                      "read_json", "file_exists", "inbox", "given_doses", "doses_given", "total_given",
                      "versions_of"},
    "writes records": {"save", "export_fhir", "write_text", "append_text", "write_json"},
    "gives treatment": {"administer"},
    "asks an AI model": {"consult", "panel"},
    "uses the network": {"http_get", "http_post"},
    "raises alerts": {"alert", "clear_alert"},
    "sends to a department": {"refer", "handover", "accept", "decline", "complete"},
    "asks a person": {"confirm", "choose", "pick", "form"},
    "releases confidential data": {"declassify"},
}


DOSE_CALLS = {"administer", "doses_given", "total_given", "given_doses"}


def uses_dose_history(prog) -> bool:
    """True when any code, imported libraries included, gives or counts doses."""
    def walk(n):
        if isinstance(n, A.Call) and isinstance(n.func, A.Name) and n.func.name in DOSE_CALLS:
            return True
        if isinstance(n, A.Node):
            return any(walk(v) for v in vars(n).values())
        if isinstance(n, (list, tuple)):
            return any(walk(v) for v in n)
        return False
    return walk(prog)


def dose_functions(prog) -> set:
    """The functions that give or count doses, directly, through calls, or through the agent
    constraints their proposals run. Only these need the dose lock."""
    total = function_effects(prog, {"doses": DOSE_CALLS}, with_constraints=True)
    return {name for name, eff in total.items() if eff}


def function_effects(prog, effects: dict | None = None, with_constraints: bool = False) -> dict:
    """What each function (and method, as Class.name) may do beyond computing, including through
    the functions it calls. Worked out from the code, so it can't fall out of date.
    with_constraints: an agent method also counts what the agent's constraints do."""
    effects = EFFECTS if effects is None else effects
    funcs, extra = {}, {}
    for item in prog.items or []:
        if isinstance(item, A.ActionDecl):
            funcs[item.name] = item
        elif isinstance(item, (A.ClassDecl, A.AgentDecl)):
            for m in getattr(item, "methods", None) or getattr(item, "actions", None) or []:
                if isinstance(m, A.ActionDecl) and not getattr(m, "generated", False):
                    funcs[f"{item.name}.{m.name}"] = m
                    if with_constraints and isinstance(item, A.AgentDecl):
                        extra[f"{item.name}.{m.name}"] = [item.constraints, item.reviews]
    direct, calls = {}, {}
    for name, fn in funcs.items():
        found, used = set(), set()

        def walk(n):
            if isinstance(n, A.Consult):
                found.add("asks an AI model")
            if isinstance(n, A.Call):
                f = n.func
                callee = f.name if isinstance(f, A.Name) else (f.name if isinstance(f, A.Member) else None)
                if isinstance(f, A.Name):         # built-ins are called by name
                    for eff, names in effects.items():
                        if callee in names:
                            found.add(eff)
                if callee:
                    used.add(callee)
            if isinstance(n, A.Node):
                for v in vars(n).values():
                    walk(v)
            elif isinstance(n, (list, tuple)):
                for x in n:
                    walk(x)
            elif isinstance(n, dict):          # named arguments
                for x in n.values():
                    walk(x)
        walk(fn.body)
        walk(extra.get(name))
        direct[name], calls[name] = found, used
    total = {k: set(v) for k, v in direct.items()}
    changed = True
    while changed:
        changed = False
        for name, used in calls.items():
            for other in funcs:
                if other.split(".")[-1] in used and other != name and not total[other] <= total[name]:
                    total[name] |= total[other]
                    changed = True
    return total


# ---- the audit trail of a running service (pulse serve --audit FILE) --------------------------
class AuditTrail:
    """An append-only file of audit entries, one JSON object per line, each chained to the one
    before by SHA-256 (`prev`, `hash`). Restarting the service continues the chain, so editing,
    deleting or reordering any line breaks it, and `pulse audit --verify FILE` finds where."""

    def __init__(self, path: str, program: str | None = None):
        """program: the source file; each entry then names the Pulse version and the SHA-256
        of the code that made the decision (v2.20), so a reviewer knows which rules ran."""
        from . import __version__
        self.path = path
        self.version = {"pulse": __version__}
        if program and os.path.isfile(program):
            self.version["program"] = _sha256(program)
        self.seq, self.prev = 0, "0" * 64
        if os.path.isfile(path):
            ok, n, last, _ = verify_trail(path)
            if not ok:
                raise ValueError(f"{path} has been altered (line {n + 1}); keep it for the investigation "
                                 "and start a new file")
            self.seq, self.prev = n, last

    def append(self, event: str, detail: dict) -> dict:
        """Add one entry. Several server workers may share the file: the file is locked while
        the entry is written, and the chain continues from the file's real last line."""
        from datetime import datetime, timezone
        with open(self.path, "a+", encoding="utf-8") as fh:
            _lock(fh)
            try:
                self.seq, self.prev = _tail(fh, self.seq, self.prev)
                entry = self._entry(event, detail, datetime, timezone)
                fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
                with open(self.path + ".head", "w", encoding="utf-8") as hf:   # copy this elsewhere to catch truncation
                    hf.write(f"{entry['seq']} {entry['hash']}\n")
            finally:
                _unlock(fh)
        self.seq, self.prev = entry["seq"], entry["hash"]
        return entry

    def _entry(self, event, detail, datetime, timezone) -> dict:
        entry = {"seq": self.seq + 1, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "event": event, **detail, "version": self.version, "prev": self.prev}
        if _key():
            entry["mac"] = "hmac-sha256"     # keyed: rewriting the file needs the key too
        entry["hash"] = _chain(self.prev, entry)
        return entry


def _lock(fh) -> None:
    try:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except ImportError:                 # Windows: one worker only, so no lock is needed
        pass


def _unlock(fh) -> None:
    try:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except ImportError:
        pass


def _tail(fh, seq: int, prev: str) -> tuple:
    """The seq and hash of the file's last entry (another worker may have written it)."""
    fh.seek(0, os.SEEK_END)
    size = fh.tell()
    if size == 0:
        return 0, "0" * 64
    back = min(size, 65536)
    fh.seek(size - back)
    lines = [x for x in fh.read().splitlines() if x.strip()]
    try:
        last = json.loads(lines[-1])
        return last["seq"], last["hash"]
    except (ValueError, KeyError, IndexError):
        return seq, prev


def _key() -> bytes:
    """PULSE_AUDIT_KEY, from the environment only (never in code or chat)."""
    return os.environ.get("PULSE_AUDIT_KEY", "").encode()


def _chain(prev: str, entry: dict) -> str:
    """SHA-256 of the entry and the previous hash; an HMAC with PULSE_AUDIT_KEY when the entry
    says it is keyed. Without a key, anyone who can edit the file could recompute the whole
    chain; with one, they can't, so keep the key off the machine that stores the trail if you can."""
    body = {k: v for k, v in entry.items() if k != "hash"}
    data = (prev + json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)).encode()
    if entry.get("mac") == "hmac-sha256":
        import hmac
        return hmac.new(_key(), data, hashlib.sha256).hexdigest()
    return hashlib.sha256(data).hexdigest()


def verify_trail(path: str, head: str | None = None) -> tuple:
    """(ok, good entries, last hash, message). Stops at the first line that breaks the chain.
    head: the last hash (or "seq hash", as in TRAIL.head) kept somewhere else; if the file no
    longer ends there, lines were cut off the end."""
    ok, n, last, msg = _verify(path)
    if ok and head:
        want = head.split()[-1]
        if last != want:
            return False, n, last, f"the trail ends at entry {n}, not at the head kept elsewhere (lines cut off the end?)"
    return ok, n, last, msg


def _verify(path: str) -> tuple:
    prev, n = "0" * 64, 0
    with open(path, encoding="utf-8") as fh:
        for n_line, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except ValueError:
                return False, n, prev, f"line {n_line} is not a JSON entry"
            if e.get("mac") == "hmac-sha256" and not _key():
                return False, n, prev, f"line {n_line} is keyed: set PULSE_AUDIT_KEY to check it"
            if e.get("prev") != prev or e.get("seq") != n + 1:
                return False, n, prev, f"line {n_line} does not follow line {n_line - 1} (deleted, moved or inserted)"
            if _chain(prev, e) != e.get("hash"):
                return False, n, prev, f"line {n_line} was changed after it was written"
            prev, n = e["hash"], n + 1
    return True, n, prev, f"{n} entries, chain intact"
