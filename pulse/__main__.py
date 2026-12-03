"""Command line: pulse {run,check,app,new,explain,version} ..."""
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


def _compile(path: str):
    """Read and verify a file. Returns (prog, syms, src, sources) or None after printing errors."""
    src = _read(path)
    if src is None:
        return None
    sources: dict = {}
    try:
        prog, syms, warnings = compile_source(src, path, sources)
    except CompileErrors as ce:
        errs = [d for d in ce.diags if d.severity == "error"]
        err_lines = {(getattr(d, "file", None), d.line) for d in errs}
        for d in ce.diags:
            # a warning on a line that already has an error is only noise
            if d.severity != "error" and (getattr(d, "file", None), d.line) in err_lines:
                continue
            print(d.render(src, path, sources), file=sys.stderr)
        kinds = sorted({d.kind for d in errs})
        print(f"\nverification failed: {len(errs)} error(s); nothing was executed", file=sys.stderr)
        print(f"for more about an error, run: pulse explain {kinds[0]}", file=sys.stderr)
        return None
    for w in warnings:
        print(w.render(src, path, sources), file=sys.stderr)
    return prog, syms, src, sources


def cmd_app(path: str, mock: str | None, port: int, host: str, staff_file: str | None = None) -> int:
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    from .app import serve
    from .model import AnthropicProvider, ModelError, ScriptedProvider
    if mock:
        try:
            ScriptedProvider(mock)
        except ModelError as e:
            print(f"pulse: {e}", file=sys.stderr)
            return 1
        make_model = lambda: ScriptedProvider(mock)   # noqa: E731  (fresh answers on "Start over")
    else:
        make_model = AnthropicProvider
    staff = None
    if staff_file:
        from .app import load_staff
        try:
            staff = load_staff(staff_file)
        except OSError as e:
            print(f"pulse: cannot read {staff_file}: {e.strerror}", file=sys.stderr)
            return 1
        print(f"Sign-in required: {len(staff)} staff loaded from {os.path.basename(staff_file)}")
    try:
        serve(prog, syms, src, path, sources, make_model, host=host, port=port, staff=staff)
    except OSError as e:
        print(f"pulse: cannot start the app on port {port}: {e.strerror}. Try --port 8001", file=sys.stderr)
        return 1
    return 0


def _rust_engine(engine: str):
    """The pulse-engine path to use, None for the Python engine, False if --engine rust and it is missing.

    auto (the default): the Rust engine when it is built, otherwise Python, without a word."""
    if engine == "python":
        return None
    from .engine import find_engine
    exe = find_engine()
    if exe is None and engine == "auto":
        return None
    if exe is None:
        print("pulse: the Rust engine is not built. Build it with:  cd engine && cargo build --release\n"
              "       (Rust itself: https://rustup.rs, or on Termux: pkg install rust)", file=sys.stderr)
        return False
    return exe


def cmd_run(path: str, check_only: bool, mock: str | None = None,
            user_name: str | None = None, user_role: str | None = None, user_dept: str | None = None,
            engine: str = "auto", audit_file: str | None = None) -> int:
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    if check_only:
        print(f"{path}: verified OK (units, PHI flow, safety cage)")
        return 0
    trail = None
    if audit_file:                   # the audit trail is written by the Python engine
        from .audit import AuditTrail
        try:
            trail = AuditTrail(audit_file, path)
        except ValueError as e:
            print(f"pulse: {e}", file=sys.stderr)
            return 1
        engine = "python"
    exe = _rust_engine(engine)
    if exe is False:
        return 1
    user = {"name": user_name, "role": user_role, "department": user_dept or ""} if user_name else None
    model = None
    if mock:
        from .model import ModelError, ScriptedProvider
        try:
            model = ScriptedProvider(mock)
        except ModelError as e:
            print(f"pulse: {e}", file=sys.stderr)
            return 1
    if exe:
        from .engine import Unsupported, run as rust_run
        try:
            # output passes straight through, unless stdout was redirected inside Python
            out = None if sys.stdout is sys.__stdout__ else print
            rust_run(prog, syms, exe, out=out, user=user, model=model)
            return 0
        except Unsupported as u:
            if engine == "rust":
                print(f"pulse: the Rust engine does not run {u} yet; using the Python engine", file=sys.stderr)
        except PulseError as e:
            sys.stdout.flush()
            print(e.diag.render(src, path, sources).replace(" error ", " runtime error ", 1), file=sys.stderr)
            return 2
    if mock:
        from .model import ScriptedProvider
        model = ScriptedProvider(mock)     # fresh answers: nothing was used on the Rust engine
    try:
        it = Interpreter(syms, model=model, user=user)
        it.trail = trail
        it.run(prog)
    except PulseError as e:
        sys.stdout.flush()
        print(e.diag.render(src, path, sources).replace(" error ", " runtime error ", 1), file=sys.stderr)
        return 2
    except RecursionError:
        sys.stdout.flush()
        print(f"{path}: runtime error [LoopLimit] functions called each other too deeply (a function that "
              "calls itself without a way to stop?)", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        raise
    except Exception as e:  # noqa: BLE001  (a bug in Pulse itself: say so plainly instead of a traceback)
        sys.stdout.flush()
        print(f"{path}: internal error [InternalError] Pulse itself failed here ({type(e).__name__}: {e}). "
              "This is a bug in Pulse, not in your program: please report it with the file.", file=sys.stderr)
        return 3
    return 0


def _model(mock):
    """The model for consult(): None means the default (Claude); False means the mock file is bad."""
    from .model import ModelError, ScriptedProvider
    if not mock:
        return None
    try:
        return ScriptedProvider(mock)
    except ModelError as e:
        print(f"pulse: {e}", file=sys.stderr)
        return False


def _staff(staff_file):
    from .app import load_staff
    try:
        return load_staff(staff_file)
    except OSError as e:
        print(f"pulse: cannot read {staff_file}: {e.strerror}", file=sys.stderr)
        return None


def cmd_serve(path: str, mock, port: int, host: str, staff_file, audit_file=None, workers: int = 1,
              tls_cert=None, tls_key=None, log: str = "text", web_dir=None) -> int:
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    if not any(fn.decl.api for fn in syms.functions.values()):
        print(f"pulse: {path} has no api functions. Mark one, e.g.  api function check(kg weight): mg {{ ... }}",
              file=sys.stderr)
        return 1
    needs_staff = [fn.name for fn in syms.functions.values() if fn.decl.api and fn.decl.api_roles]
    staff = None
    if staff_file:
        staff = _staff(staff_file)
        if staff is None:
            return 1
    elif needs_staff:
        print(f"pulse: {', '.join(needs_staff)} need signed-in staff: add --staff staff.csv", file=sys.stderr)
        return 1
    model = _model(mock)
    if model is False:
        return 1
    from .service import find_web, make_interpreter, serve
    web = find_web(path, web_dir)
    if web_dir and web is None:
        print(f"pulse: --web {web_dir} is not a folder", file=sys.stderr)
        return 1
    try:
        interp = make_interpreter(prog, syms, model)
    except PulseError as e:
        print(e.diag.render(src, path, sources).replace(" error ", " runtime error ", 1), file=sys.stderr)
        return 2
    if audit_file:
        from .audit import AuditTrail
        try:
            interp.trail = AuditTrail(audit_file, path)
        except ValueError as e:
            print(f"pulse: {e}", file=sys.stderr)
            return 1
        print(f"Audit trail: {audit_file} (check it with: pulse audit --verify {audit_file})")
    try:
        from .audit import dose_functions, uses_dose_history
        interp.uses_doses = uses_dose_history(prog)
        interp.dose_apis = dose_functions(prog)
        if workers > 1 and not getattr(interp, "store_path", None) and interp.uses_doses:
            print("pulse: this program keeps its dose history in memory (no records(...) file), so each worker "
                  "would see only its own doses; running 1 worker. Save records to share them.", file=sys.stderr)
            workers = 1
        if bool(tls_cert) != bool(tls_key):
            print("pulse: HTTPS needs both --tls-cert and --tls-key", file=sys.stderr)
            return 1
        serve(interp, staff, host=host, port=port, title=os.path.basename(path), workers=max(1, workers),
              tls=(tls_cert, tls_key) if tls_cert else None, json_log=(log == "json"), web=web)
    except OSError as e:
        print(f"pulse: cannot start on port {port}: {e.strerror}. Try --port 8081", file=sys.stderr)
        return 1
    return 0


def cmd_call(path: str, name: str, data: str, mock, staff_file, user, pin) -> int:
    """Run one api function and print the JSON reply: for scripts, PHP's shell_exec, Java's ProcessBuilder."""
    import json
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    staff = _staff(staff_file) if staff_file else None
    if staff_file and staff is None:
        return 1
    model = _model(mock)
    if model is False:
        return 1
    from .service import handle, make_interpreter
    try:
        interp = make_interpreter(prog, syms, model, out=lambda s: print(s, file=sys.stderr, flush=True))
    except PulseError as e:
        print(e.diag.render(src, path, sources).replace(" error ", " runtime error ", 1), file=sys.stderr)
        return 2
    if data == "-":
        data = sys.stdin.read()
    code, body = handle(interp, staff, name, data.encode("utf-8"), user, pin)
    print(json.dumps(body, ensure_ascii=False, indent=1))
    return 0 if code == 200 else 2


def cmd_trace(path: str, mock, md_out: str | None) -> int:
    """Run the tests and print the traceability matrix: requirement -> code -> tests -> result."""
    from . import trace as TR
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    tr = getattr(syms, "trace", None)
    if not tr:
        print(f'{path}: no requirements. Declare one, e.g.  requirement DOSE_CAP "A dose is never above 1 g" risk high;')
        return 1
    model = _model(mock)
    if model is False:
        return 1
    from .service import NoPerson
    interp = Interpreter(syms, out=lambda *_: None, model=model, ask=NoPerson())
    results = {}
    for t, (_name, err) in zip(syms.tests, interp.run_tests(prog)):
        results[id(t)] = "passed" if err is None else f"FAILED ({err.diag.kind}: {err.diag.message})"
    req_rows = TR.rows(tr, results)
    haz_rows = TR.hazard_rows(tr, req_rows)
    print(TR.text_report(path, req_rows, haz_rows))
    if md_out:
        with open(md_out, "w", encoding="utf-8") as fh:
            fh.write(TR.markdown_report(path, req_rows, haz_rows, __version__))
        print(f"\nWrote {md_out}")
    bad = any(r["status"] != "verified" for r in req_rows) or any(h["status"] != "controlled" for h in haz_rows)
    return 2 if bad else 0


def cmd_test(path: str, mock, engine: str = "auto") -> int:
    """Run the program's 'test "name" { ... }' blocks (not its main code)."""
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    if not syms.tests:
        print(f'{path}: no tests yet. A test checks that your code gives the right answer. Add one, for example:\n'
              f'    test "weights add up" {{\n        assert 2 kg + 500 g == 2.5 kg;\n    }}\n'
              f'then press Test again. Run (not Test) runs the program itself.')
        return 1
    model = _model(mock)
    if model is False:
        return 1
    out = []
    from .service import NoPerson
    interp = Interpreter(syms, out=out.append, model=model, ask=NoPerson())
    failed = 0
    results = None
    exe = _rust_engine(engine)
    if exe is False:
        return 1
    if exe and not mock:
        from .engine import Unsupported, run_tests as rust_tests
        try:
            results = rust_tests(prog, syms, exe)
        except Unsupported as u:
            if engine == "rust":
                print(f"pulse: the Rust engine does not run {u} yet; using the Python engine", file=sys.stderr)
    if results is None:
        results = interp.run_tests(prog)
    for name, err in results:
        if err is None:
            print(f"  PASS  {name}")
        else:
            failed += 1
            print(f"  FAIL  {name}")
            print("        " + err.diag.render(src, path, sources).replace("\n", "\n        "))
    total = len(syms.tests)
    print(f"\n{total - failed} passed, {failed} failed")
    return 0 if failed == 0 else 2


def cmd_fmt(paths: list, check: bool, stdout: bool) -> int:
    """Tidy the layout of .pulse files (pulse fmt)."""
    from .errors import PulseError as _PE
    from .fmt import format_source, same_tokens
    changed = 0
    for path in paths:
        src = _read(path)
        if src is None:
            return 1
        try:
            new = format_source(src)
            ok = same_tokens(src, new)
        except _PE as e:
            print(e.diag.render(src, path, {}), file=sys.stderr)
            return 1
        if not ok:
            print(f"pulse fmt: {path}: left unchanged (tidying would change its tokens; please report this)",
                  file=sys.stderr)
            return 1
        if stdout:
            print(new, end="")
            continue
        if new != src:
            changed += 1
            if check:
                print(f"{path}: would be tidied")
            else:
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(new)
                print(f"tidied {path}")
    if check:
        if changed == 0:
            print("all files are tidy")
        return 1 if changed else 0
    if not stdout and changed == 0:
        print("already tidy")
    return 0


def cmd_doc(path: str, out: str | None) -> int:
    """Write a Markdown clinical safety summary of a program."""
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    from .docgen import generate
    title = os.path.splitext(os.path.basename(path))[0]
    text = generate(prog, syms, title)
    if out == "-":
        print(text, end="")
        return 0
    out = out or os.path.splitext(path)[0] + "_safety.md"
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {out}")
    return 0


def cmd_audit(path: str, out: str | None, verify: bool = False, head: str | None = None) -> int:
    """Print (or write) the compliance and security report of a program, or check an audit trail."""
    if verify:
        from .audit import verify_trail
        try:
            if head and os.path.isfile(head):
                with open(head, encoding="utf-8") as hf:
                    head = hf.read().strip()
            ok, _, _, msg = verify_trail(path, head)
        except OSError as e:
            print(f"pulse: cannot read {path}: {e.strerror}", file=sys.stderr)
            return 1
        print(f"{path}: {'OK' if ok else 'ALTERED'}: {msg}")
        return 0 if ok else 2
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src, sources = compiled
    from .audit import report
    text = report(prog, syms, path)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {out}")
    else:
        print(text, end="")
    return 0


def cmd_build(path: str, target: str, out: str | None) -> int:
    """Compile a verified Pulse program into a standalone target artifact."""
    if target != "c":
        print(f"pulse: unsupported build target '{target}' (supported: c)", file=sys.stderr)
        return 1
    compiled = _compile(path)
    if compiled is None:
        return 1
    prog, syms, src_text, sources = compiled
    from .c_target import emit_c99, emit_c99_split
    try:
        emit_c99(prog, source_name=path)    # refuses what the device could not start with
    except ValueError as err:
        print(f"{path}: error [LimitError] {err}", file=sys.stderr)
        return 1
    if out and out.endswith(".c"):          # v2.19: NAME.c + NAME.h
        h_path = out[:-2] + ".h"
        h_code, c_code = emit_c99_split(prog, h_path, source_name=path)
        with open(h_path, "w", encoding="utf-8") as fh:
            fh.write(h_code)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(c_code)
        print(f"wrote {h_path} and {out}")
        return 0
    c_code = emit_c99(prog, source_name=path)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(c_code)
        print(f"wrote {out}")
    else:
        print(c_code, end="")
    return 0


def cmd_new(name: str) -> int:
    if os.path.exists(name):
        print(f"pulse: '{name}' already exists", file=sys.stderr)
        return 1
    os.makedirs(name)
    base = os.path.basename(os.path.normpath(name))
    with open(os.path.join(name, "main.pulse"), "w", encoding="utf-8") as fh:
        fh.write(TEMPLATE.format(name=base))
    from .packages import init_project
    init_project(name, base)
    print(f"Created {name}/main.pulse and {name}/pulse.json\n\n  cd {name}\n  pulse run main.pulse\n  argon            (open it in the Argon IDE)")
    return 0


def cmd_lib_tools(args) -> int:
    """pulse lib new / lib check / publish / retire"""
    from . import packages as P
    try:
        if args.command == "lib" and args.lib_command == "new":
            parent = args.dir or os.path.join(P.find_project(os.getcwd()) or os.getcwd(), "libs")
            folder = P.new_library(parent, args.name, args.description or "")
            rel = os.path.relpath(folder)
            print(f"created {rel}/ with {args.name}.pulse, {args.name}_test.pulse, README.md and {P.LIB_MANIFEST}")
            print(f"next:  pulse lib check {rel}    then  pulse install ./{rel}")
            return 0
        if args.command == "lib" and args.lib_command == "check":
            problems = P.check_library(args.folder)
            if problems:
                for p in problems:
                    print(f"problem: {p}", file=sys.stderr)
                return 1
            meta, _ = P._from_folder(args.folder)
            print(f"{meta['name']} {meta['version']} is ready: it compiles, only declares things, and its tests pass")
            return 0
        if args.command == "publish":
            P.publish(args.folder, args.registry)
            return 0
        if args.command == "retire":
            P.retire(args.spec, args.reason or "", args.replacement, args.registry, args.undo)
            return 0
    except P.PackageError as e:
        print(f"pulse: {e}", file=sys.stderr)
        return 1
    print("pulse lib: use  pulse lib new NAME  or  pulse lib check FOLDER", file=sys.stderr)
    return 2


def cmd_libs(args) -> int:
    """pulse install / remove / libs / init"""
    from . import packages as P
    root = P.library_root(os.getcwd())
    try:
        if args.command == "init":
            path = P.init_project(os.getcwd())
            print(f"project file: {path}")
            return 0
        if args.command == "install":
            if not args.names:
                P.install_all(root)
                return 0
            if not P.find_project(os.getcwd()):
                P.init_project(os.getcwd())
                root = os.getcwd()
                print("created pulse.json for this project")
            for n in args.names:
                P.install(root, n)
            return 0
        if args.command == "remove":
            for n in args.names:
                P.remove(root, n)
            return 0
        # libs
        have = P.installed(root)
        print(f"Installed in {os.path.join(root, P.MODULES)}:" if have else "No libraries installed here yet.")
        for n, m in have.items():
            print(f"  {n} {m.get('version', '?')}  {m.get('description', '')}")
        try:
            avail = P.available()
        except P.PackageError as e:
            print(f"\n(could not read the library list: {e})")
            return 0
        print("\nAvailable (pulse install <name>):")
        for n, p in sorted(avail.items()):
            mark = " (installed)" if n in have else ""
            note = P._retired(p, None) or P._retired(p, p.get("latest"))
            if note:
                mark += f" [retired: {note.get('reason', '')}" + (f"; use {note['replacement']}" if note.get("replacement") else "") + "]"
            print(f"  {n} {p.get('latest', '')}{mark}  {p.get('description', '')}")
        return 0
    except P.PackageError as e:
        print(f"pulse: {e}", file=sys.stderr)
        return 1


EXPLAIN = {
    "SyntaxError": """Pulse could not read the code: something is missing or in the wrong place.
Check the marked spot for a missing ')' or '}', a misspelt keyword, or a stray symbol.
  let dose = (weight * 15 mg/kg      <- missing ')'""",
    "NameError": """You used a name Pulse doesn't know: a variable, field, class or action.
Usually a typo, or a variable used before its 'let'. The hint suggests the closest name.
  let dose = 5 mg
  print(dosee)                      <- did you mean 'dose'?""",
    "TypeError": """A value of the wrong kind was used, e.g. Text where a Number is needed,
a missing argument, or an action that doesn't return on every path.
  let age: Number = "forty"         <- Text, not a Number""",
    "UnitError": """Units don't match. Pulse checks units before running, like a pharmacist would.
You can't add mg to mL, or compare a dose to a bare number. Units of the same kind
(mg, g, mcg) convert automatically.
  dose + 5 mL                        <- mass + volume
  dose > 4000                        <- write 4000 mg
  dose.to(mcg)                       <- fine: same kind""",
    "NominalTypeError": """Two values share a unit but mean different things, e.g. systolic vs
diastolic blood pressure (both mmHg). Pulse stops you swapping them by accident.
If you really mean it, convert both to the plain unit with .to(mmHg).""",
    "PHILeak": """Confidential patient data (PHI) could reach an output. Fields marked
'confidential' can't be printed, logged, sent to an AI agent, copied into normal fields,
or even revealed by an 'if' around a print. Anything worked out from them is confidential
too. Use .deidentify() or pseudonymize() first, or release one result with declassify()
(listed by pulse audit).
  print(patient.name)                                         <- blocked
  print(pseudonymize(patient.national_id))                    <- fine
  print(advice_for("efavirenz", [cyp2b6(patient.cyp2b6)]))    <- blocked: worked out from a genotype
  print(declassify(advice_for("efavirenz", [cyp2b6(patient.cyp2b6)]), reason: "prescriber"))  <- fine
  print(declassify(patient.cyp2b6, reason: "x"))              <- blocked: the genotype itself""",
    "SafetyCage": """An AI agent's output isn't safely fenced in. Every agent action must say
what it returns, be guarded by a 'constraint', and only reach a patient through
signoff(proposal, by: "...") followed by administer(proposal).
If specialists objected in a panel(), the proposal has an open conflict: a clinician must
first call resolve(proposal, by: "...", accept: true/false, note: "...").""",
    "Explainability": (
        "An agent returned a bare decision. Every agent answer needs a reason:\n"
        '  return dose because "15 mg/kg weight-based dose"'
    ),
    "LimitError": """A value is outside the physiological 'limit' declared on the field,
e.g. heart_rate: bpm limit 20 bpm .. 250 bpm, given 400 bpm.""",
    "PhysiologicalLimit": """At runtime, a field was set outside its declared 'limit'. The program
stops rather than store an impossible clinical value (often a sensor glitch).""",
    "SafetyViolation": """A 'require' rule failed while running. 'require cond else "reason"'
stops the program when cond is false.""",
    "ModelError": """A consult() call to the AI model failed: no internet, no API key
(set ANTHROPIC_API_KEY), the 'anthropic' package isn't installed (pip install anthropic),
or the model's answer was unusable, e.g. a dose in mL when mg was expected.
To practise without a key, run:  pulse run --mock answers.json file.pulse""",
    "ImportError": """An 'import "file.pulse"' failed: the file wasn't found, or it contains
statements. Imported files may only hold declarations (class, agent, action, type).""",
    "DataError": """Data from outside the program (a CSV file from load(), or a form) could not
be turned into the class: a column or field is missing, a value is not a number, or the
unit is the wrong kind. The message names the file and row, or the form field.
  weight
  16 stone                          <- unknown unit; write 16 kg""",
    "FhirError": """A class can't be loaded from FHIR records as written. Each field needs a
source: fhir "<LOINC code>" for a measurement, fhir "Patient.name" (and similar) for patient
details, or a default value. Fields that identify a patient must be confidential.
  weight: kg  fhir "29463-7"        <- body weight Observation
  confidential name: Text  fhir "Patient.name" """,
    "TraceError": """A requirement or hazard isn't fully traced. Every requirement needs code that
satisfies it and a test that verifies it; every hazard needs requirements that mitigate it.
  requirement DOSE_CAP "A dose is never above 1 g" risk high;
  function dose(kg w): mg satisfies DOSE_CAP { ... }
  test "the cap holds" verifies DOSE_CAP { assert dose(90 kg) == 1000 mg; }
  hazard OVERDOSE "Liver damage" severity critical mitigated by DOSE_CAP;
Run 'pulse trace file.pulse' for the full matrix.""",
    "KeyError": """A map was read with a key it doesn't have. Check first with map.has(key),
or use map.get(key, default).""",
    "Thrown": """Your program ran 'throw "message"' and no 'catch' handled it. Wrap the code in
  try { ... } catch (e) { ... }
to handle it. Safety stops (limits, require rules, sign-off) can never be caught.""",
    "Unauthorized": """An api call needs a signed-in member of staff. Send the headers
X-Pulse-User and X-Pulse-Pin (or HTTP Basic auth) matching the --staff file.""",
    "Forbidden": """The signed-in person's role is not one of the roles the api function was
declared 'for', e.g.  api function chart(...): Child for "Doctor", "Nurse" { ... }""",
    "MissingCase": """A switch over an enum does not handle every value, e.g. a triage switch
without 'queue', or a match leaves values uncovered: an enum value without an arm, a gap
between number bands such as 9 .. 11 and 12 .. 20 (what does 11.5 score?), or a match on Text
without 'else'. Add the missing cases, write bands as 9 ..< 12 then 12 ..< 21 so they meet,
or add 'default -> ...' / 'else -> ...'. Pulse insists because a forgotten case is a silent
gap in care.""",
    "BandOverlap": """Two bands of a match both cover some value, e.g. 90 mmHg .. 140 mmHg and
140 mmHg .. 180 mmHg both cover 140. Then the order of the arms would decide the answer.
Decide which band the edge belongs to and end the other with ..< (90 mmHg ..< 140 mmHg).""",
    "ContractViolation": """A requires (what a function needs from its caller), an ensures (what it
promises to return; 'result' is the value) or an invariant (what is always true of an object)
was false. With numbers written in the call it is found before running. It can't be caught:
a broken contract means the program is wrong. Fix the caller for requires; fix the function
or class for ensures and invariant.""",
    "MachineError": """A state machine can't work as written: a state can't be reached from the
start, a non-final state has no way out (add an event, or mark it 'final'), an event leaves a
final state, a state name is misspelt, an event is written twice, or code sets 'state' or
'history' directly (call an event instead).""",
    "TransitionError": """A machine event was called in a state it can't happen from, or its
'when' guard was false. Check first with machine.can("event"), or handle it:
  try { pump.pause(); } catch (e) { ... }""",
    "ConstError": """A 'const' was changed. Constants (const MAX_DAILY = 4 g;) can't be assigned
again; use 'var' or 'let' for values that change.""",
    "CodeError": """A clinical code is not valid: an ICD-10 or ICD-11 code has the wrong shape, or a
LOINC or SNOMED CT code fails its check digit (usually a typing mistake). Examples:
  ICD10("J18.9")   ICD11("1F40.0")   LOINC("8310-5")   SNOMED("38341003")
ICD-11 codes never use the letters I or O.""",
    "AssertionFailed": """An 'assert' in a test (or in code) was false, or 'assert throws "Kind" { }'
did not get that error. Run 'pulse test file.pulse' to see every failing test.""",
    "LoopLimit": """A while loop ran over 10 million times and was stopped. Check that its
condition eventually becomes false.""",
    "SecretInCode": """A password is written inside a database or web address in the program, e.g.
records("postgres://pulse:secret@host/ward"). Anyone who can read the code (or its git
history) could read it. Remove it and set it in the terminal instead:
    export PULSE_DB_PASSWORD='...'
Pulse reads it from there when it connects.""",
    "RegexError": """A pattern given to matches(), find_all() or replace_all() is not a valid
regular expression, e.g. an unclosed [ or (. Escape special characters with a
backslash: "\\." for a dot, "\\(" for a bracket.""",
    "ProtocolError": """A class or agent says it 'follows' (implements) a protocol but is missing
one of its functions, or has one with different parameter or return types.""",
    "PrivateAccess": """A private or protected field or function was used from outside its class.
Call a public function of the class instead.""",
}


def cmd_explain_file(path: str, fix: bool) -> int:
    """The coding friend in the terminal: every error in plain words, and with --fix the
    certain fixes applied to the file (a copy of the old version is kept as FILE.bak)."""
    from . import friend
    try:
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
    except OSError as e:
        print(f"pulse: cannot read {path}: {e.strerror}")
        return 1
    if not fix:
        items = friend.explain_all(src, path)
        if not items:
            print("No errors: Pulse checked units, privacy and safety.")
            return 0
        print(friend.text_report(items), end="")
        if any(h["fixes"] for h in items):
            print(f"To apply the fixes marked 'Fix:', run: pulse explain {path} --fix")
        return 2
    original, applied = src, []
    for _ in range(25):                      # one fix at a time, then check again
        items = friend.explain_all(src, path)
        todo = next((h for h in items if h["fixes"]), None)
        if not todo:
            break
        f = todo["fixes"][0]
        src = friend.apply(src, f)
        applied.append(f"line {todo['line']}: {f['title']}")
    if not applied:
        print("No fix to apply." if friend.explain_all(src, path) else "No errors: nothing to fix.")
    else:
        with open(path + ".bak", "w", encoding="utf-8") as fh:
            fh.write(original)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(src)
        print("Fixed:\n  " + "\n  ".join(applied) + f"\n(The old version is in {path}.bak)")
    left = friend.explain_all(src, path)
    if left:
        print("\nStill to do by hand:\n")
        print(friend.text_report(left), end="")
        return 2
    return 0


def cmd_explain(kind: str | None) -> int:
    if not kind or kind not in EXPLAIN:
        if kind:
            print(f"pulse: no explanation for '{kind}'\n")
        print("Error kinds: " + ", ".join(EXPLAIN))
        return 0 if not kind else 1
    print(f"{kind}\n{'-' * len(kind)}\n{EXPLAIN[kind]}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pulse", description="Pulse: a language for clinical software and medical AI agents")
    ap.add_argument("--version", action="version", version=f"pulse {__version__}")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")
    p_run = sub.add_parser("run", help="verify a .pulse file, then run it")
    p_run.add_argument("file")
    p_run.add_argument("--mock", metavar="ANSWERS.json",
                       help="answer consult() calls from a JSON file instead of calling a real AI model")
    p_app = sub.add_parser("app", help="run a .pulse file as a web page (for form() and confirm())")
    p_app.add_argument("file")
    p_app.add_argument("--mock", metavar="ANSWERS.json", help="answer consult() calls from a JSON file")
    p_app.add_argument("--port", type=int, default=8000)
    p_app.add_argument("--staff", metavar="STAFF.csv",
                       help="require sign-in: a CSV with columns name, role, pin (or pin_sha256)")
    p_app.add_argument("--host", default="127.0.0.1",
                       help="address to listen on (default: this device only)")
    p_run.add_argument("--user", metavar="NAME", help="who is running it (used by confirm() and the audit log)")
    p_run.add_argument("--audit", metavar="TRAIL.jsonl", help="append every audit entry (prompts, tool calls, constraints, refusals, transitions) to a tamper-evident file")
    p_run.add_argument("--role", metavar="ROLE", default="Clinician", help="their role, e.g. Nurse or Doctor")
    p_run.add_argument("--department", metavar="NAME", help="their department, e.g. Emergency")
    p_run.add_argument("--engine", choices=["auto", "python", "rust"], default="auto",
                       help="auto (default): the Rust engine if it is built, else Python; python or rust to choose")
    p_serve = sub.add_parser("serve", help="answer 'api function' calls as a JSON web service (for PHP, Java, ...)")
    p_serve.add_argument("file")
    p_serve.add_argument("--mock", metavar="ANSWERS.json", help="answer consult() calls from a JSON file")
    env = os.environ.get          # v2.21: every option can also come from the environment (containers)
    p_serve.add_argument("--port", type=int, default=int(env("PULSE_PORT", "8080")))
    p_serve.add_argument("--host", default=env("PULSE_HOST", "127.0.0.1"), help="address to listen on (default: this device only)")
    p_serve.add_argument("--staff", metavar="STAFF.csv", default=env("PULSE_STAFF"), help="staff who may sign in: name, role, pin (or pin_sha256)")
    p_serve.add_argument("--audit", metavar="TRAIL.jsonl", default=env("PULSE_AUDIT"), help="append every call, contract check and refusal to a tamper-evident audit file")
    p_serve.add_argument("--workers", type=int, default=int(env("PULSE_WORKERS", "1")), help="isolated worker processes sharing the port (Linux, macOS, Termux)")
    p_serve.add_argument("--tls-cert", default=env("PULSE_TLS_CERT"), metavar="CERT.pem", help="serve HTTPS with this certificate")
    p_serve.add_argument("--tls-key", default=env("PULSE_TLS_KEY"), metavar="KEY.pem", help="the certificate's private key")
    p_serve.add_argument("--log", choices=("text", "json"), default=env("PULSE_LOG", "text"), help="json: one JSON line per request, for log collectors")
    p_serve.add_argument("--web", metavar="FOLDER", help="serve your own pages (HTML, JavaScript, CSS) from this folder "
                         "at / (default: a folder called web/ next to the program, if it has an index.html)")
    p_call = sub.add_parser("call", help="run one api function with JSON arguments and print the JSON reply")
    p_call.add_argument("file")
    p_call.add_argument("function")
    p_call.add_argument("json", nargs="?", default="{}", help='arguments as a JSON object, or - to read stdin')
    p_call.add_argument("--mock", metavar="ANSWERS.json")
    p_call.add_argument("--staff", metavar="STAFF.csv")
    p_call.add_argument("--user", metavar="NAME")
    p_call.add_argument("--pin", metavar="PIN")
    p_test = sub.add_parser("test", help="run the test \"...\" { } blocks in a .pulse file")
    p_test.add_argument("file")
    p_test.add_argument("--engine", choices=["auto", "python", "rust"], default="auto",
                        help="auto (default): the Rust engine if it is built, else Python; python or rust to choose")
    p_test.add_argument("--mock", metavar="ANSWERS.json")
    p_trace = sub.add_parser("trace", help="the traceability matrix: requirements, the code and tests behind "
                             "them, and the hazards they control")
    p_trace.add_argument("file")
    p_trace.add_argument("--md", metavar="OUT.md", help="also write the matrix as Markdown, for an auditor")
    p_trace.add_argument("--mock", metavar="ANSWERS.json")
    sub.add_parser("repl", help="try Pulse one line at a time")
    p_fmt = sub.add_parser("fmt", help="tidy the layout of .pulse files (indentation, spaces, blank lines)")
    p_fmt.add_argument("files", nargs="+")
    p_fmt.add_argument("--check", action="store_true", help="only report files that would change (exit 1 if any)")
    p_fmt.add_argument("--stdout", action="store_true", help="print the tidied code instead of writing the file")
    p_build = sub.add_parser("build", help="emit deterministic code for a target (e.g. --target c)")
    p_build.add_argument("file")
    p_build.add_argument("--target", required=True, help="build target (e.g. c)")
    p_build.add_argument("-o", "--out", metavar="FILE.c", help="output file path (defaults to stdout)")
    p_doc = sub.add_parser("doc", help="write a Markdown clinical safety summary of a .pulse file")
    p_doc.add_argument("file")
    p_doc.add_argument("-o", "--out", metavar="FILE.md", help="where to write it (default: <file>_safety.md; - for screen)")
    p_audit = sub.add_parser("audit", help="compliance report: confidential fields, declassify() releases, agents, library hashes")
    p_audit.add_argument("file")
    p_audit.add_argument("-o", "--out", metavar="FILE.md")
    p_audit.add_argument("--verify", action="store_true", help="check an audit trail file (from pulse serve --audit) for changes")
    p_audit.add_argument("--head", metavar="HASH_OR_FILE", help="with --verify: the last hash kept elsewhere (a copy of TRAIL.head), to catch lines cut off the end")
    p_check = sub.add_parser("check", help="verify a .pulse file without running it")
    p_check.add_argument("file")
    p_new = sub.add_parser("new", help="create a new project folder with a starter program")
    p_new.add_argument("name")
    p_inst = sub.add_parser("install", help="install Pulse libraries (no names: everything in pulse.json)")
    p_inst.add_argument("names", nargs="*", help="library names, name@1.0.0, or a library folder")
    p_rm = sub.add_parser("remove", help="remove installed Pulse libraries")
    p_rm.add_argument("names", nargs="+")
    sub.add_parser("libs", help="list installed and available Pulse libraries")
    p_lib = sub.add_parser("lib", help="write your own library: pulse lib new NAME, pulse lib check FOLDER")
    lib_sub = p_lib.add_subparsers(dest="lib_command")
    p_lib_new = lib_sub.add_parser("new", help="create a starter library (in libs/ of this project)")
    p_lib_new.add_argument("name")
    p_lib_new.add_argument("--description", "-d", help="one line saying what it does")
    p_lib_new.add_argument("--dir", help="the folder to create it in (default: libs/ in this project)")
    p_lib_check = lib_sub.add_parser("check", help="check a library is ready to install or publish")
    p_lib_check.add_argument("folder")
    p_pub = sub.add_parser("publish", help="add a library version to a registry so others can install it")
    p_pub.add_argument("folder")
    p_pub.add_argument("--registry", help="registry folder (default: PULSE_REGISTRY, else Pulse's own registry/)")
    p_ret = sub.add_parser("retire", help="stop new installs of a library version (or of the whole library)")
    p_ret.add_argument("spec", help="name@1.0.0 for one version, or name for every version")
    p_ret.add_argument("--reason", "-r", help="why (shown to people who try to install it)")
    p_ret.add_argument("--replacement", help="the library to use instead")
    p_ret.add_argument("--registry", help="registry folder (default: PULSE_REGISTRY, else Pulse's own registry/)")
    p_ret.add_argument("--undo", action="store_true", help="un-retire it")
    sub.add_parser("init", help="make this folder a Pulse project (creates pulse.json)")
    p_argon = sub.add_parser("argon", help="open the Argon IDE in your browser")
    p_argon.add_argument("folder", nargs="?", default=".")
    p_argon.add_argument("--port", type=int, default=7700)
    p_argon.add_argument("--no-browser", action="store_true", help="don't try to open a browser")
    from .argon.server import add_app_flags
    add_app_flags(p_argon)
    p_agent = sub.add_parser("agent", help="the coding agent in the terminal: it writes and checks Pulse for you")
    p_agent.add_argument("task", nargs="?", help="what to build (asked if left out)")
    p_agent.add_argument("--provider", help="model service: claude, openai, gemini, openrouter, groq, deepseek, "
                         "mistral, together, ollama, lmstudio or custom (default: the first with a key set)")
    p_agent.add_argument("--model", help="model name (default for Claude: claude-opus-5-5)")
    p_agent.add_argument("--auto", action="store_true", help="apply changes that pass every Pulse check without asking")
    p_agent.add_argument("--limit", type=float, metavar="DOLLARS", help="stop when it has spent this much (e.g. 2)")
    p_agent.add_argument("--dir", default=".", help="the project folder (default: this folder)")
    p_explain = sub.add_parser("explain", help="explain an error kind (pulse explain UnitError), or every error "
                               "in a file in plain words (pulse explain FILE, --fix to apply the certain fixes)")
    p_explain.add_argument("kind", nargs="?", help="an error kind, or a .pulse file")
    p_explain.add_argument("--fix", action="store_true", help="with a file: apply the fixes Pulse is certain of")
    sub.add_parser("version", help="print the Pulse version")
    sub.add_parser("lsp", help="run the Pulse language server (for VS Code, Neovim and other editors)")
    p_debug = sub.add_parser("debug", help="run a .pulse file in the debugger: breakpoints, stepping, variables")
    p_debug.add_argument("file")
    p_debug.add_argument("--break", "-b", dest="breaks", action="append", default=[], metavar="LINE",
                         help="stop at this line (may be given several times)")
    p_debug.add_argument("--mock", metavar="ANSWERS.json", help="answer consult() calls from a JSON file")
    p_debug.add_argument("--json", action="store_true", help="speak JSON lines (used by Argon)")
    sub.add_parser("dap", help="run the Pulse debug adapter (Debug Adapter Protocol, for VS Code)")
    ns = ap.parse_args(argv)
    if ns.command == "lsp":
        from .lsp import main as lsp_main
        return lsp_main()
    if ns.command == "debug":
        from .debugger import cli as debug_cli
        return debug_cli(ns.file, ns.breaks, ns.mock, ns.json)
    if ns.command == "dap":
        from .dap import main as dap_main
        return dap_main()
    if ns.command == "run":
        return cmd_run(ns.file, False, ns.mock, ns.user, ns.role, ns.department, ns.engine, ns.audit)
    if ns.command == "app":
        return cmd_app(ns.file, ns.mock, ns.port, ns.host, ns.staff)
    if ns.command == "serve":
        return cmd_serve(ns.file, ns.mock, ns.port, ns.host, ns.staff, ns.audit, ns.workers, ns.tls_cert, ns.tls_key, ns.log, ns.web)
    if ns.command == "call":
        return cmd_call(ns.file, ns.function, ns.json, ns.mock, ns.staff, ns.user, ns.pin)
    if ns.command == "test":
        return cmd_test(ns.file, ns.mock, ns.engine)
    if ns.command == "trace":
        return cmd_trace(ns.file, ns.mock, ns.md)
    if ns.command == "check":
        return cmd_run(ns.file, True)
    if ns.command == "repl":
        from .repl import main as repl_main
        return repl_main()
    if ns.command == "fmt":
        return cmd_fmt(ns.files, ns.check, ns.stdout)
    if ns.command == "build":
        return cmd_build(ns.file, ns.target, ns.out)
    if ns.command == "doc":
        return cmd_doc(ns.file, ns.out)
    if ns.command == "audit":
        return cmd_audit(ns.file, ns.out, ns.verify, ns.head)
    if ns.command == "new":
        return cmd_new(ns.name)
    if ns.command in ("lib", "publish", "retire"):
        return cmd_lib_tools(ns)
    if ns.command in ("install", "remove", "libs", "init"):
        return cmd_libs(ns)
    if ns.command == "argon":
        from .argon.server import run_cli as argon_cli
        return argon_cli(ns)
    if ns.command == "agent":
        from .argon.terminal_agent import run as agent_run
        return agent_run(ns.dir, ns.task, ns.provider, ns.model, ns.auto, ns.limit)
    if ns.command == "explain":
        if ns.kind and (ns.kind.endswith(".pulse") or os.path.isfile(ns.kind)):
            return cmd_explain_file(ns.kind, ns.fix)
        return cmd_explain(ns.kind)
    print(f"pulse {__version__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
