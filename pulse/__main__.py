"""Command line: pulse {run,check,new,version} ..."""
from __future__ import annotations

import argparse
import os
import sys

from . import CompileErrors, PulseError, compile_source, __version__
from .interpreter import Interpreter

TEMPLATE = '''// {name}: a new Pulse program.
// Run it with:  pulse run main.pulse

class Patient {{
    confidential name: Text
    age: Number
    weight: kg limit 0.3 kg .. 400 kg
}}

agent DosingAgent {{
    action propose(p: Deidentified<Patient>) -> mg {{
        return p.weight * 15 mg/kg because "15 mg/kg weight-based dose"
    }}

    constraint ceiling(dose: mg) {{
        require dose <= 2 g else "exceeds 2 g single-dose ceiling"
    }}
}}

let patient = Patient(name: "Test Patient", age: 40, weight: 70 kg)
let proposal = DosingAgent().propose(patient.deidentify())
print(proposal)

signoff(proposal, by: "Dr. Example")
administer(proposal)
'''


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError as e:
        print(f"pulse: cannot read {path}: {e.strerror}", file=sys.stderr)
        return None


def cmd_run(path: str, check_only: bool) -> int:
    src = _read(path)
    if src is None:
        return 1
    try:
        prog, syms, warnings = compile_source(src)
    except CompileErrors as ce:
        errs = [d for d in ce.diags if d.severity == "error"]
        for d in ce.diags:
            print(d.render(src, path), file=sys.stderr)
        print(f"\nverification failed: {len(errs)} error(s); nothing was executed", file=sys.stderr)
        return 1
    for w in warnings:
        print(w.render(src, path), file=sys.stderr)
    if check_only:
        print(f"{path}: verified OK (units, PHI flow, safety cage)")
        return 0
    try:
        Interpreter(syms).run(prog)
    except PulseError as e:
        sys.stdout.flush()
        print(e.diag.render(src, path).replace(" error ", " runtime error ", 1), file=sys.stderr)
        return 2
    return 0


def cmd_new(name: str) -> int:
    if os.path.exists(name):
        print(f"pulse: '{name}' already exists", file=sys.stderr)
        return 1
    os.makedirs(name)
    base = os.path.basename(os.path.normpath(name))
    with open(os.path.join(name, "main.pulse"), "w", encoding="utf-8") as fh:
        fh.write(TEMPLATE.format(name=base))
    print(f"Created {name}/main.pulse\n\n  cd {name}\n  pulse run main.pulse")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pulse", description="Pulse: a language for clinical software and medical AI agents")
    ap.add_argument("--version", action="version", version=f"pulse {__version__}")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")
    p_run = sub.add_parser("run", help="verify a .pulse file, then run it")
    p_run.add_argument("file")
    p_check = sub.add_parser("check", help="verify a .pulse file without running it")
    p_check.add_argument("file")
    p_new = sub.add_parser("new", help="create a new project folder with a starter program")
    p_new.add_argument("name")
    sub.add_parser("version", help="print the Pulse version")
    ns = ap.parse_args(argv)
    if ns.command == "run":
        return cmd_run(ns.file, False)
    if ns.command == "check":
        return cmd_run(ns.file, True)
    if ns.command == "new":
        return cmd_new(ns.name)
    print(f"pulse {__version__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
