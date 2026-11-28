"""The Argon simulator engine: run a Pulse program safely and report what happened.

Nothing real is touched: files the program writes go to a throwaway folder, records()
uses a throwaway copy of the database, web services and the AI model are not called, and
nobody is asked anything (form/confirm stop the simulation with a note). Values of
variables that hold confidential data are never shown.

Run as a separate process with a time limit (argon/server.py does this):
    python -m pulse.argon.simulate path/to/file.pulse  < source  > json
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import time

from .. import compile_source
from ..errors import CompileErrors, PulseError


class _NoAI:
    def ask(self, *a, **k):
        from ..model import ModelError
        raise ModelError("the simulator does not ask the AI model; add an answers.json next to the file "
                         "to simulate answers, or press Run")


class _NoPerson:
    retry = False

    def __call__(self, kind, spec):
        raise PulseError("DataError", f"the program asks a person here ({kind}); press Run to answer it")


def _diag(d) -> dict:
    return {"kind": d.kind, "message": d.message, "line": d.line, "col": d.col, "hint": d.hint,
            "file": d.file, "severity": getattr(d, "severity", "error")}


def _plain(v, depth=0):
    """A short display form of a runtime value (confidential fields already redacted by fmt)."""
    from ..interpreter import fmt
    text = fmt(v)
    return text if len(text) <= 300 else text[:297] + "..."


def _records_only(v) -> bool:
    from ..interpreter import Instance, PSet, PQueue
    if isinstance(v, Instance):
        return True
    if isinstance(v, (list, PSet, PQueue)):
        items = list(v)
        return bool(items) and all(isinstance(x, Instance) for x in items)
    return False


def simulate(path: str, src: str) -> dict:
    from ..interpreter import Interpreter
    result = {"ok": False, "output": [], "problems": [], "alerts": [], "doses": [], "logs": [],
              "files": [], "variables": [], "audit": [], "stopped": None, "ms": 0}
    t0 = time.time()
    try:
        prog, syms, warnings = compile_source(src, path)
    except CompileErrors as ce:
        result["problems"] = [_diag(d) for d in ce.diags]
        result["ms"] = int((time.time() - t0) * 1000)
        return result
    except PulseError as e:
        result["problems"] = [_diag(e.diag)]
        return result
    result["problems"] = [_diag(d) for d in warnings]
    model = _NoAI()
    folder = os.path.dirname(os.path.abspath(path))
    for name in (os.path.splitext(os.path.basename(path))[0] + "_answers.json", "answers.json"):
        mock = os.path.join(folder, name)
        if os.path.isfile(mock):
            from ..model import ScriptedProvider, ModelError
            try:
                model = ScriptedProvider(mock)
            except ModelError:
                pass
            break
    sandbox = tempfile.mkdtemp(prefix="argon-sim-")
    out = result["output"]
    interp = Interpreter(syms, out=lambda s: out.append(str(s)), model=model, ask=_NoPerson(),
                         user={"name": "Simulator", "role": "Clinician"})
    interp.sandbox = sandbox
    err_stream = io.StringIO()
    old_err = sys.stderr
    sys.stderr = err_stream                     # log() lines are collected below instead
    try:
        interp.run(prog)
        result["ok"] = True
    except PulseError as e:
        result["stopped"] = _diag(e.diag)
    except RecursionError:
        result["stopped"] = {"kind": "LoopLimit", "message": "functions called each other too deeply",
                             "line": 0, "col": 0, "hint": None, "file": path, "severity": "error"}
    except Exception as e:                      # an interpreter bug: report it, don't crash the IDE
        result["stopped"] = {"kind": "InternalError", "message": f"{type(e).__name__}: {e}", "line": 0,
                             "col": 0, "hint": "please report this", "file": path, "severity": "error"}
    finally:
        sys.stderr = old_err
    try:
        for a in interp.alert_list:
            f = a.fields
            result["alerts"].append({"message": f.get("message"), "level": f.get("level"),
                                     "status": f.get("status"), "key": f.get("key")})
        for d in interp.history:
            result["doses"].append({"source": d.get("source"), "value": _plain(d.get("value")),
                                    "by": d.get("by"), "trace": d.get("trace")})
        result["logs"] = [{"level": x["level"], "message": x["message"], "line": x["line"]} for x in interp.logs]
        for rel in sorted(interp.sandbox_writes):
            p = os.path.join(sandbox, "files", rel)
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    text = fh.read(4000)
            except OSError:
                text = ""
            result["files"].append({"name": rel, "preview": text})
        env = getattr(interp, "top_env", None)
        if env is not None:
            for name, (tname, secret) in syms.top_vars.items():
                if name not in env.vars:
                    continue
                v = env.vars[name]
                shown = not secret or _records_only(v)    # records print with confidential fields redacted
                result["variables"].append({"name": name, "type": tname,
                                            "value": _plain(v) if shown else "<confidential>"})
        for a in interp.audit[-200:]:
            entry = {k: v for k, v in a.items() if k not in ("prev", "hash")}
            result["audit"].append(json.loads(json.dumps(entry, default=str)))
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
    result["ms"] = int((time.time() - t0) * 1000)
    return result


def main() -> int:
    path = sys.argv[1]
    src = sys.stdin.read()
    sys.setrecursionlimit(4000)
    res = simulate(path, src)
    sys.stdout.write(json.dumps(res, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
