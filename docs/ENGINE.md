# The Rust engine (Pulse 2.0, everything since 2.2)

Pulse 2.0 can run programs on a bytecode virtual machine written in Rust. It is much faster
than the Python engine on loops, recursion and number work: a benchmark of loops, recursion
and lambdas went from 6.3 s to 0.17 s, about 37 times faster, counting the checks Python still runs first.

Since Pulse 2.1 it is the default once it is built: `pulse run program.pulse` uses it, and
quietly lets Python run anything it does not run yet. Choose an engine yourself with
`--engine python` or `--engine rust` (which says when it falls back).

```
python -m pulse run program.pulse                  # Rust if built, otherwise Python
python -m pulse run --engine python program.pulse  # always Python
python -m pulse test --engine rust program_test.pulse
```

## What stays the same

Every safety check still happens before anything runs, in the same Python front end:
units, PHI taint, `declassify`, the safety cage and every other compile-time error. Only a
program that passed all of them is handed to the Rust engine. Output, numbers, units and
runtime errors (kind, message, line) are the same on both engines.

## How it works

1. `pulse/export.py` writes the checked program as JSON, with the facts the checker worked
   out (number types, enum values, unit hints).
2. `engine/` (Rust) compiles it to bytecode: local variables become slots, calls are resolved
   ahead of time, `try`/`catch`/`finally` become handler tables.
3. The virtual machine runs the bytecode with Pulse's own random number generator, the same
   number printing and the same unit conversion as the Python engine.

## Everything runs on Rust (Pulse 2.2)

Since Pulse 2.2 the Rust engine runs every part of the language: numbers with units, text,
lists, maps, sets, queues, records, inheritance, enums, functions, methods, lambdas, every
loop, `switch`, `try`/`catch`/`finally` (including `return` and `break` out of a `finally`),
tests, dates, clinical codes, JSON, files, HL7 v2, CSV and FHIR, and also:

- **agents and the safety cage**: proposals, constraints, `review` and `panel`, `resolve`,
  `signoff` (with `signoff by` roles and the signed-in user), `administer`, and dose history
  (`doses_given`, `total_given`, `given_doses`);
- **the audit log**: the same entries and the same SHA-256 hash chain, so `audit_log()` and
  `verify_audit()` print exactly what the Python engine prints;
- **events and departments**: `on`/`emit`, `alert`, `refer`, `handover`, `inbox`, `accept`,
  `decline`, `complete` and `responsible`;
- **text tools**: `redact`, `mentions` and `extract`, with the same rules as before.

`tools/engine_check.py` runs 333 programs (every guide example, every program in
`examples/`, every library's tests) on both engines: all 333 give the same output and
errors, and none falls back to Python.

## The host bridge: the outside world

Some things are not part of the language but of the world around it: the AI model behind
`consult()`, the person who answers `form()`, `choose()`, `pick()` and `confirm()`, the records
database (`records`, `save`, `find`, `find_by_id`, `versions_of`), FHIR files (`load_fhir`,
`export_fhir`) and web requests (`http_get`, `http_post`).

For those the Rust engine asks Python, which already has the Claude client, the terminal
questions, SQLite/PostgreSQL with encryption and the FHIR reader. The engine sends one
request line, Python does only the outside call and answers, and the engine carries on.
Everything around the call (checks, messages, the audit entry, the record's limits) still
happens in Rust. If the AI calls one of your functions as a tool, Python asks the engine to
run it. `pulse/host.py` and `engine/src/host.rs` describe the exact lines.

So `--mock answers.json` and `--user` work on the Rust engine too, and a records file
written on one engine opens on the other. Your API key and `PULSE_DB_KEY` stay in the
environment of the Python process, as before; they never travel to the engine.

## When Python runs it instead

If a future feature reaches the Rust engine before it learns it, the engine says so before
running anything and the Python engine runs the program instead, so nothing is half-run:

```
pulse: the Rust engine does not run SomethingNew yet; using the Python engine
```

`pulse app`, `pulse serve`, `pulse call` and `pulse repl` still use the Python engine, and so
do `test` blocks that ask a person or open records. They give the same results; they are
just not sped up yet.

## Building it

You need Rust (it builds the same on Linux, macOS, Windows and Termux on Android):

```
pkg install rust            # Termux; elsewhere see https://rustup.rs
cd engine
cargo build --release
```

Pulse finds the engine at `engine/target/release/pulse-engine`, or at the path in
`PULSE_ENGINE`, or as `pulse-engine` on your PATH.

## Checking that both engines agree

```
python tools/engine_check.py -v
```

runs every guide example, every program in `examples/` and every library's tests on both
engines and compares the results. CI runs it on every push; a single difference fails the run.

For each program it compares the printed output, the test results, and any runtime error:
its kind (such as `UnitError`, `PrivacyError` or `ContractViolation`), its message and its
line. CI runs it with `--strict`, so a program the Rust engine can't run (a fallback) also
fails the run. Programs the checker rejects are not run on either engine, because both share
one checker; programs that need someone typing answers are skipped too. The summary line
counts both.

## Parity matrix

What runs where, as of Pulse 2.8.1.

| Part | Python engine | Rust engine | Checked by |
| :--- | :---: | :---: | :--- |
| Checking (units, privacy, safety cage, contracts, `match` bands, machines) | yes | shared (Python front end) | one implementation, nothing to drift |
| The whole language, tests, audit log, events | yes | yes | `engine_check --strict`: 333 programs |
| HL7 v2, CSV, JSON, dates, clinical codes | yes | yes | `engine_check` |
| AI (`consult`), people (`form`, `choose`, `pick`, `confirm`), records, FHIR files, web requests | yes | through the host bridge (Python does only the outside call) | `engine_check`, `tests/test_engine.py` |
| `pulse app`, `pulse serve`, `pulse call`, `pulse repl` | yes | not yet | the same results; they are not sped up |
| `test` blocks that ask a person or open records | yes | not yet | `pytest` |

**Why the Python engine stays.** The Python engine is the reference: it is what runs when Rust
is not built (for example on a phone without the Rust toolchain), and the checker, which is
where Pulse's safety guarantees live, is shared by both engines. Making Rust the only
runtime would need the checker in Rust too, and a second checker would be a far bigger
drift risk than a second runner. So the plan is the reverse: one checker, two runners, and
`engine_check --strict` proving on every push that the runners agree.
