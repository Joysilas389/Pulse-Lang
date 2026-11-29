"""Compare the Rust engine with the Python engine on every program we have.

    python tools/engine_check.py            # summary
    python tools/engine_check.py -v         # also list each difference and fallback
    python tools/engine_check.py --strict   # also fail when the Rust engine can't run a program (CI)

Sources: the runnable examples in docs/guide, every .pulse file in examples/, and the
test blocks of every library in registry/. For each program both engines must give the
same output and the same runtime error (kind, message, line). A program the Rust engine
does not run yet counts as a fallback, not a failure.
"""
from __future__ import annotations

import collections
import glob
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from pulse import compile_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.engine import Unsupported, find_engine, run as rust_run, run_tests as rust_tests  # noqa: E402
from pulse.errors import CompileErrors, PulseError  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.service import NoPerson  # noqa: E402
from guide_check import blocks  # noqa: E402


def err_key(e):
    if e is not None and e.diag.kind == "PythonCrash":     # e.g. no API key: the line is not known
        return (e.diag.kind, e.diag.message)
    return None if e is None else (e.diag.kind, e.diag.message, e.diag.line)


def snapshot(folder):
    """The records files (*.db) in a folder and their bytes, so a run can be undone."""
    return folder, {f: open(f, "rb").read() for f in glob.glob(os.path.join(folder, "*.db"))}


def restore(snap):
    folder, saved = snap
    for f in glob.glob(os.path.join(folder, "*.db*")):
        if f not in saved:
            os.remove(f)
    for f, data in saved.items():
        with open(f, "wb") as fh:
            fh.write(data)


def py_run(prog, syms):
    out = []
    try:
        Interpreter(syms, out=out.append, ask=NoPerson()).run(prog)
        return out, None
    except PulseError as e:
        return out, e
    except Exception as e:  # noqa: BLE001
        return out, PulseError("PythonCrash", f"{type(e).__name__}: {e}")


def compare(label, src, path, exe, stats, verbose):
    try:
        prog, syms, _ = compile_source(src, path)
    except (CompileErrors, PulseError):
        stats["skipped"] += 1        # rejected before running: both engines share one checker
        return
    if syms.tests and not any(True for _ in prog.items if type(_).__name__ not in
                              ("ClassDecl", "ActionDecl", "TestDecl", "Import", "FileImport", "EnumDecl",
                               "TypeDecl", "ProtocolDecl", "Let")):
        py = [(n, err_key(e)) for n, e in Interpreter(syms, out=lambda *_: None, ask=NoPerson()).run_tests(prog)]
        try:
            rs = [(n, err_key(e)) for n, e in rust_tests(prog, syms, exe)]
        except Unsupported as u:
            stats["fallback"] += 1
            stats["why"][str(u)] += 1
            return
        kind = "tests"
    else:
        dbs = snapshot(os.path.dirname(path))
        py_out, py_err = py_run(prog, syms)
        if py_err is not None and py_err.diag.kind in ("ModelError", "PythonCrash", "DataError") and \
                "input" in py_err.diag.message:
            stats["skipped"] += 1    # needs a person typing answers
            return
        restore(dbs)        # both engines start from the same records files
        rs_out = []
        try:
            try:
                rust_run(prog, syms, exe, out=rs_out.append, ask=NoPerson())
            finally:
                restore(dbs)
            rs_err = None
        except Unsupported as u:
            stats["fallback"] += 1
            stats["why"][str(u)] += 1
            return
        except PulseError as e:
            rs_err = e
        py, rs = ("\n".join(py_out), err_key(py_err)), ("\n".join(rs_out), err_key(rs_err))
        kind = "run"
    if py == rs:
        stats["same"] += 1
    else:
        stats["differ"] += 1
        if verbose:
            print(f"DIFFERS ({kind}): {label}")
            print("  python:", json.dumps(py)[:600])
            print("  rust:  ", json.dumps(rs)[:600])


def main():
    verbose = "-v" in sys.argv
    strict = "--strict" in sys.argv
    exe = find_engine()
    if exe is None:
        print("the Rust engine is not built: cd engine && cargo build --release")
        return 1
    stats = {"same": 0, "differ": 0, "fallback": 0, "skipped": 0, "why": collections.Counter()}
    old_cwd = os.getcwd()
    # guide examples
    docs = [f for d in ("get-started", "guide", "reference", "api", "book")
            for f in sorted(glob.glob(os.path.join(ROOT, "docs", d, "*.md")))]
    for chapter in docs:
        with open(chapter, encoding="utf-8") as fh:
            text = fh.read()
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            for kind, start, _end, body, opts in blocks(text):
                if "file" in opts:
                    with open(os.path.join(folder, opts["file"]), "w", encoding="utf-8") as fh:
                        fh.write(body + "\n")
                    continue
                if kind != "pulse" or opts:
                    continue
                path = os.path.join(folder, "example.pulse")
                compare(f"{os.path.basename(chapter)}:{start + 1}", body, path, exe, stats, verbose)
            os.chdir(old_cwd)
    # example programs
    for path in sorted(glob.glob(os.path.join(ROOT, "examples", "**", "*.pulse"), recursive=True)):
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        os.chdir(os.path.dirname(path))
        compare(os.path.relpath(path, ROOT), src, path, exe, stats, verbose)
        os.chdir(old_cwd)
    # library tests
    with open(os.path.join(ROOT, "registry", "index.json"), encoding="utf-8") as fh:
        names = sorted(json.load(fh)["packages"])
    folder = tempfile.mkdtemp()
    old = os.environ.get("PULSE_REGISTRY")
    os.environ["PULSE_REGISTRY"] = os.path.join(ROOT, "registry")
    try:
        P.init_project(folder)
        for n in names:
            P.install(folder, n, out=lambda *_: None)
        for n in names:
            path = os.path.join(folder, "pulse_modules", n, f"{n}_test.pulse")
            with open(path, encoding="utf-8") as fh:
                compare(f"library {n}", fh.read(), path, exe, stats, verbose)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if old is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = old
    total = stats["same"] + stats["differ"] + stats["fallback"]
    print(f"{total} programs: {stats['same']} same on both engines, {stats['differ']} differ, "
          f"{stats['fallback']} fall back to Python"
          f" ({stats['skipped']} more not run: they fail the checker or need typed answers)")
    if verbose and stats["why"]:
        print("fallback reasons:")
        for why, n in stats["why"].most_common():
            print(f"  {n:4}  {why}")
    if strict and stats["fallback"]:
        print("--strict: every program must run on the Rust engine")
    return 1 if stats["differ"] or (strict and stats["fallback"]) else 0


if __name__ == "__main__":
    sys.exit(main())
