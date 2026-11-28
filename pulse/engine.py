"""Run a checked program on the Rust engine (v2.0), if it is installed.

The Python front end checks the program first (units, PHI flow, safety cage), exports it
(pulse/export.py) and hands it to `pulse-engine`. If the program uses something the Rust
engine does not run yet, the engine says so before running anything and the Python
engine runs it instead.

Where the engine is looked for, in order: PULSE_ENGINE (a path), engine/target/release/
in the Pulse checkout, then `pulse-engine` on PATH. Build it with:

    cd engine && cargo build --release
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

from .errors import PulseError
from .export import export

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = "pulse-engine.exe" if os.name == "nt" else "pulse-engine"


def find_engine() -> str | None:
    env = os.environ.get("PULSE_ENGINE")
    if env:
        return env if os.path.isfile(env) else None
    local = os.path.join(ROOT, "engine", "target", "release", EXE)
    if os.path.isfile(local):
        return local
    return shutil.which("pulse-engine")


class Unsupported(Exception):
    """The Rust engine cannot run this program yet; nothing was executed."""


def _error(text: str) -> PulseError:
    last = [ln for ln in text.strip().splitlines() if ln.startswith("{")]
    if not last:
        return PulseError("InternalError", text.strip() or "the Rust engine stopped unexpectedly")
    d = json.loads(last[-1])
    return PulseError(d["kind"], d["message"], d["line"], d["col"], d.get("hint"), file=d.get("file") or None)


def run(prog, syms, exe: str, out=None, user: dict | None = None, model=None, ask=None) -> None:
    """Run the main code. Output goes to `out` (a function taking one line) or to stdout.
    `model` answers consult() and `ask` answers form()/confirm() (defaults as in the Python
    engine). Raises Unsupported (nothing ran) or PulseError (a runtime error)."""
    info: dict = {}
    data = export(prog, syms, user, info).encode() + b"\n"
    fd, report = tempfile.mkstemp(prefix="pulse-engine-", suffix=".txt")
    os.close(fd)
    try:
        if info["host"]:
            # the engine asks this process for AI answers, forms, records and web requests
            from .host import Host
            sys.stdout.flush()
            proc = subprocess.Popen([exe, "run", report], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            proc.stdin.write(data)
            proc.stdin.flush()
            host = Host(syms, info["consults"], proc, out=out, model=model, ask=ask, user=user)
            ok = False
            try:
                host.serve()
                ok = True
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                if not ok:
                    proc.kill()
                proc.wait()
                store = host.it.store
                if store is not None:       # one run is one transaction, as in the Python engine
                    store.commit() if ok and proc.returncode == 0 else store.rollback()
                    host.it.store = None
            r = proc
            stdout = None
        elif out is None:
            sys.stdout.flush()
            sys.stderr.flush()
            r = subprocess.run([exe, "run", report], input=data)   # the program's output goes straight through
            stdout = None
        else:
            r = subprocess.run([exe, "run", report], input=data, capture_output=True)
            stdout = r.stdout.decode()
            if r.stderr:
                print(r.stderr.decode(), end="", file=sys.stderr)
        with open(report, encoding="utf-8") as fh:
            stderr = fh.read()
    finally:
        os.remove(report)
    if r.returncode == 3:
        raise Unsupported(stderr.strip().removeprefix("unsupported: "))
    if stdout is not None:
        for line in stdout.splitlines():
            out(line)
    if r.returncode == 2:
        raise _error(stderr)
    if r.returncode != 0:
        raise PulseError("InternalError", stderr.strip() or f"the Rust engine stopped (code {r.returncode})")


def run_tests(prog, syms, exe: str) -> list:
    """Run the test blocks. Returns [(name, None | PulseError)]; raises Unsupported."""
    r = subprocess.run([exe, "test"], input=export(prog, syms).encode() + b"\n", capture_output=True)
    if r.returncode == 3:
        raise Unsupported(r.stderr.decode().strip().removeprefix("unsupported: "))
    if r.returncode != 0:
        raise PulseError("InternalError", r.stderr.decode().strip() or "the Rust engine stopped")
    results = []
    for line in r.stdout.decode().splitlines():
        d = json.loads(line)
        e = d["error"]
        results.append((d["name"], None if e is None else
                        PulseError(e["kind"], e["message"], e["line"], e["col"], e.get("hint"), file=e.get("file") or None)))
    return results
