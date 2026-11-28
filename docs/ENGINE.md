# The Rust engine (Pulse 2.0)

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

## When Python runs it instead

The Rust engine does not run everything yet. Before running anything, it checks whether the
program (including any library code it can reach) uses something it does not have. If it
does, it says so and the Python engine runs the program instead. So nothing is half-run,
and you never get different results:

```
pulse: the Rust engine does not run AgentDecl yet; using the Python engine
```

Runs on the Rust engine: numbers with units, text, lists, maps, sets, queues, records,
inheritance, enums, functions, methods, lambdas, every loop, `switch`, `try`/`catch`/
`finally`, `assert`, tests, dates, clinical codes (ICD-10, ICD-11, LOINC, SNOMED CT),
JSON output, text files, HL7 v2 fields, `pseudonymize`, `random_seed`/`random_int`/`shuffle`,
and reading data with `load` (CSV), `from_json` and `read_json`, `now()` and `wait()`.

Runs on Python: agents and the safety cage at run time (proposals, reviews, sign-off,
`administer`), `consult()`, `records()`/`save`/`find`, departments, events (`on`/`emit`),
`form`/`confirm`/`choose`/`pick`, `redact`/`mentions`/`extract`, HTTP and `audit_log()`.

The safety cage stays on Python on purpose. It is the part of Pulse that decides whether a
dose may be given, so it has one implementation that is reviewed and tested, not two that
could drift apart. These programs spend their time waiting for an AI model, a database or a
person, not computing, so a faster engine would not make them noticeably quicker.

29 of the 30 libraries in the registry run their tests on the Rust engine.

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
