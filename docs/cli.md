# Command-line reference

```
pulse <command> [options] [arguments]
```

If your system has no `pulse` command, run `python -m pulse` (Windows: `py -m pulse`) with
the same arguments. `pulse --help` lists the commands, and `pulse <command> --help` shows a
command's options.

| Command | Purpose |
| :--- | :--- |
| [`run`](#pulse-run) | Verify a program, then run it |
| [`check`](#pulse-check) | Verify a program without running it |
| [`test`](#pulse-test) | Run a program's `test` blocks |
| [`repl`](#pulse-repl) | Try Pulse one line at a time |
| [`fmt`](#pulse-fmt) | Tidy the layout of `.pulse` files |
| [`doc`](#pulse-doc) | Write a clinical safety summary in Markdown |
| [`audit`](#pulse-audit) | Write a compliance report |
| [`explain`](#pulse-explain) | Explain an error kind |
| [`app`](#pulse-app) | Run a program as a web page |
| [`serve`](#pulse-serve) | Offer `api function`s as a JSON web service |
| [`call`](#pulse-call) | Run one `api function` from the command line |
| [`new`](#pulse-new) | Create a project folder with a starter program |
| [`init`](#pulse-init) | Make the current folder a Pulse project |
| [`install`](#pulse-install) | Install libraries |
| [`remove`](#pulse-remove) | Remove libraries |
| [`libs`](#pulse-libs) | List installed and available libraries |
| [`argon`](#pulse-argon) | Open the Argon IDE in your browser |
| [`agent`](#pulse-agent) | The coding agent in the terminal |
| [`version`](#pulse-version) | Print the Pulse version |

## Exit codes

Every command uses the same exit codes, so scripts and CI can rely on them:

| Code | Meaning |
| :--- | :--- |
| `0` | Success |
| `1` | The program did not verify (compile errors), a file was missing, or the options were wrong. Nothing was run. |
| `2` | The program stopped while running: a runtime error or a safety stop (for example `PhysiologicalLimit` or `SafetyCage`). For `test`: at least one test failed. |

## Environment variables

| Variable | Used by | Meaning |
| :--- | :--- | :--- |
| `ANTHROPIC_API_KEY` | `consult()` | Your Anthropic API key. Set it in the terminal, never in code. |
| `PULSE_MODEL` | `consult()` | The Claude model (default `claude-opus-5-5`) |
| `PULSE_EFFORT` | `consult()` | `low`, `medium` (default) or `high` |
| `PULSE_MODEL_PROVIDER` | `consult()` | `claude` (default) or `medgemma` (MedGemma on a Hugging Face Space: no GPU, no paid key) |
| `HF_TOKEN` | `consult()` with `medgemma` | Your Hugging Face token (optional; gives you your own daily GPU time) |
| `PULSE_HF_SPACE` | `consult()` with `medgemma` | The Space to call (default `pedrottic/medgemma-2`) |
| `PULSE_MEDGEMMA_MODEL` | `consult()` with `medgemma` | `4b` (default) or `26b` |
| `PULSE_DB_KEY` | `records(..., encrypted: true)` | The passphrase that encrypts saved records |
| `PULSE_DB_PASSWORD` | `records("postgres://...")` | The PostgreSQL password |
| `PULSE_DB_CA` | `records("postgres://...")` | A CA certificate file for the database's TLS |
| `PULSE_PSEUDONYM_KEY` | `pseudonymize()` | The secret key behind pseudonyms. Set your own in production. |
| `PULSE_ENGINE` | `run`, `test` | The path of the Rust engine, if it is not in `engine/target/release` |
| `PULSE_REGISTRY` | `install`, `libs` | A library registry folder or URL to use first |
| `PULSE_AGENT_PRICE` | `agent`, `argon` | `"input,output"`: a model's price in dollars per million tokens, for services whose price Argon doesn't know |
| `NO_COLOR` | all | Turn off coloured output |

---

## pulse run

Verify a program, then run it.

```
pulse run [--engine auto|python|rust] [--mock ANSWERS.json] [--audit TRAIL.jsonl]
          [--user NAME] [--role ROLE] [--department NAME] FILE
```

| Option | Meaning |
| :--- | :--- |
| `FILE` | The `.pulse` file to run |
| `--engine auto` | Default. The Rust engine if it is built, otherwise the Python engine. |
| `--engine python` | Always use the Python engine |
| `--engine rust` | Use the Rust engine, and say so if Python has to run the program instead |
| `--mock ANSWERS.json` | Answer `consult()` calls from a JSON file instead of a real AI model |
| `--audit TRAIL.jsonl` | Append every audit entry (prompts and answers, tool calls, proposals and their constraint results, alerts, state changes) to a tamper-evident file, checked with `pulse audit --verify`. Runs on the Python engine. |
| `--user NAME` | Who is running the program. Used by `signoff(p)`, `confirm()`, departments and the audit log. |
| `--role ROLE` | That person's role, for example `Nurse` or `Doctor` |
| `--department NAME` | That person's department, for example `Emergency` |

The program is verified first. If verification fails, the errors are printed and nothing
runs (exit code 1). Runtime errors are printed with the line that caused them (exit code 2).

```sh
pulse run examples/01_dosing.pulse
pulse run --user "Akua Mensah" --role Nurse ward.pulse
pulse run --mock answers.json agent.pulse
```

### Mock answer files

A mock file is a JSON list with one answer per `consult()` call, in order:

```json
[
  {"value": 240, "unit": "mg", "reason": "15 mg/kg for a 16 kg child"},
  {"value": "dengue", "reason": "fever, rash and low platelets"}
]
```

An entry `{"tool": "name", "input": {...}}` makes the model call that tool first. An entry
`{"error": "timeout"}` or `{"error": "any message"}` makes that call fail with `ModelError`,
to test what the program does when the model is slow or down. A real model that takes longer
than `PULSE_MODEL_TIMEOUT` seconds (default 60) fails the same way.

## pulse check

Verify a program without running it: units, patient-data flow, the safety cage, types and
every other compile-time rule.

```
pulse check FILE
```

```sh
pulse check examples/02_privacy.pulse
```

Prints `FILE: verified OK (units, PHI flow, safety cage)` and exits with 0, or prints the
errors and exits with 1.

## pulse test

Run every `test "name" { ... }` block in a file. See [Testing](guide/19-testing.md).

```
pulse test [--engine auto|python|rust] [--mock ANSWERS.json] FILE
```

Prints `PASS` or `FAIL` for each test. Exits with 0 when all pass and 2 when any fails.

## pulse repl

Try Pulse one line at a time, with every check. Each line is verified together with the
lines before it, so errors are exactly those `pulse run` would give.

```
pulse repl
```

| Command | Does |
| :--- | :--- |
| `:help` | List the commands |
| `:show` | Show the lines kept so far |
| `:reset` | Start again with an empty program |
| `:quit` | Leave (or press Ctrl+D; Windows: Ctrl+Z then Enter) |

## pulse fmt

Tidy the layout of `.pulse` files: indentation, spacing and blank lines. It never changes
what a program means. If tidying would change any token, the file is left as it is.

```
pulse fmt [--check] [--stdout] FILE [FILE ...]
```

| Option | Meaning |
| :--- | :--- |
| `--check` | Only list the files that would change; exit with 1 if any would |
| `--stdout` | Print the tidied code instead of writing the file |

## pulse doc

Write a clinical safety summary of a program in Markdown: its agents, their constraints and
sign-off roles, confidential fields, limits and doc comments.

```
pulse doc [-o FILE.md] FILE
```

| Option | Meaning |
| :--- | :--- |
| `-o`, `--out FILE.md` | Where to write it. The default is `<file>_safety.md`; `-` prints it to the screen. |

## pulse audit

Write a compliance report: confidential fields, every `declassify()` release with its
reason, agents and their safeguards, the effects of each function, and the checksums of
installed libraries.

**Effects (v2.20)** are worked out from the code, so they can't go out of date: for each
function and method, what it may do beyond computing, including through the functions it
calls: reads records, writes records, gives treatment, asks an AI model, uses the network,
raises alerts, sends to a department, asks a person, releases confidential data. A function
that only computes is not listed.

```
pulse audit [-o FILE.md] FILE
pulse audit --verify TRAIL.jsonl
```

Without `-o`, the report is printed to the screen. `--verify` checks an audit trail written by
`pulse serve --audit`: it prints `OK` and the number of entries, or `ALTERED` and the first line
that was changed, deleted, moved or inserted (exit code 2). Lines cut off the end can't be
detected from the file alone: copy `TRAIL.head` (written after every entry) somewhere else and
check with `pulse audit --verify TRAIL.jsonl --head COPY`. Every `pulse serve` option can also be
set in the environment: `PULSE_PORT`, `PULSE_HOST`, `PULSE_WORKERS`, `PULSE_STAFF`, `PULSE_AUDIT`,
`PULSE_TLS_CERT`, `PULSE_TLS_KEY`, `PULSE_LOG`. `GET /health` and `GET /metrics` are always on. Since v2.20 every entry also has
`version`: the Pulse version and the SHA-256 of the program that made the decision, so a
reviewer can tell which rules were running.

## pulse explain

Explain what an error kind means, or every error in a file, in plain words.

```
pulse explain [KIND]
pulse explain FILE [--fix]
```

With a kind, it explains that kind with an example. Without one, it lists them all. Every
error kind is described in the [error reference](guide/23-error-reference.md).

With a file, the **coding friend** looks at each error in it and says what happened, why
Pulse stops it, and what Pulse expects, with a wrong and a right example. Where the fix is
certain (a misspelt name, a unit written `seconds` instead of `s`, a bare number compared
with a dose, a missing `)` or `}`, `=` where `==` was meant, one of Pulse's own words used
as a name) it shows the fix. `--fix` applies those fixes to the file, one at a time,
checking again after each, and keeps the old version as `FILE.bak`. Anything that needs a
decision is explained, never guessed.

```sh
pulse explain PHILeak
pulse explain ward.pulse
pulse explain ward.pulse --fix
```

Exit code: 0 when the file has no errors (after `--fix`, when none are left), 2 when errors
remain.

## pulse app

Run a program as a web page, so `form()`, `choose()`, `pick()` and `confirm()` show up as
forms on a phone or computer. See [Asking people](guide/16-asking-people.md).

```
pulse app [--port PORT] [--host HOST] [--staff STAFF.csv] [--mock ANSWERS.json] FILE
```

| Option | Meaning |
| :--- | :--- |
| `--port PORT` | The port (default `8000`): open `http://127.0.0.1:8000` |
| `--host HOST` | The address to listen on. The default is this device only. Use `0.0.0.0` to allow other devices on the network. |
| `--staff STAFF.csv` | Require sign-in. The CSV has the columns `name`, `role` and `pin` (or `pin_sha256`). |
| `--mock ANSWERS.json` | Answer `consult()` from a file |
| `--web FOLDER` | v2.22: serve your own pages (HTML, JavaScript, CSS, images) from this folder at `/`. Without it, a folder called `web/` next to the program is served when it has an `index.html`. Only files inside the folder, of known types, are served, never hidden files. The page to try every function is then at `/explorer`. |

The pages are built with Bootstrap 5, which ships inside Pulse: nothing is loaded from the
internet, and the pages allow no outside scripts.

## pulse serve

Offer a program's `api function`s as a JSON web service, so programs in PHP, Java,
JavaScript or anything else can call them. See [The web](guide/21-web.md).

```
pulse serve [--port PORT] [--host HOST] [--staff STAFF.csv] [--audit TRAIL.jsonl] [--web FOLDER] [--mock ANSWERS.json] FILE
```

| Option | Meaning |
| :--- | :--- |
| `--port PORT` | The port (default `8080`) |
| `--host HOST` | The address to listen on (default: this device only) |
| `--staff STAFF.csv` | Staff who may sign in. Required when any function is limited to roles (`api function f() for "Doctor"`). |
| `--workers N` | v2.21: run N isolated worker processes sharing the port (Linux, macOS, Termux). See [production](PRODUCTION.md). |
| `--tls-cert CERT.pem`, `--tls-key KEY.pem` | v2.21: serve HTTPS. |
| `--log json` | v2.21: one JSON line per request (time, worker, function, status, user, ms), never request values. |
| `--audit TRAIL.jsonl` | Append every call to a tamper-evident audit file: who called which function, the answer's HTTP status, and for a refusal the error kind and message (a broken contract, a missing role). Each line is chained to the one before by SHA-256; a restart continues the chain, and the server refuses to start on a file that was altered. Check it with `pulse audit --verify`. Each call is recorded before it runs (if the file can't be written, the call is refused with 503 and nothing is done). A refusal is recorded by its kind; its message is copied only when it comes from the program (a contract, a limit, a role), never when it quotes the request, which may hold patient data. Set `PULSE_AUDIT_KEY` in the environment to chain the entries with HMAC-SHA256 instead of plain SHA-256: then someone who can edit the file can't recompute the chain without the key, and `--verify` needs the same key. |
| `--mock ANSWERS.json` | Answer `consult()` from a file |

| Request | Reply |
| :--- | :--- |
| `GET /` from a browser | A page to try every api function (built with Bootstrap 5) |
| `GET /` from a program, or `GET /api` | The list of api functions, their parameters, return types and roles |
| `POST /api/<name>` with a JSON object of arguments | `{"ok": true, "result": ...}` or `{"ok": false, "error": KIND, "message": ...}` |

## pulse trace

Run the tests and print the traceability matrix: each `requirement`, the functions, methods
or classes that `satisfies` it, the tests that `verifies` it and their results, and each
`hazard` with the requirements that mitigate it. See
[Requirements and hazards](guide/31-requirements.md).

```
pulse trace [--md OUT.md] [--mock ANSWERS.json] FILE
```

| Option | Meaning |
| :--- | :--- |
| `--md OUT.md` | Also write the matrix as Markdown tables, to give an auditor or attach to a release |
| `--mock ANSWERS.json` | Answer `consult()` in the tests from a file |

The exit code is 0 when every requirement is verified and every hazard controlled, 2 when a
test fails, and 1 when the program doesn't pass its checks.

## pulse call

Run one `api function` with JSON arguments and print the JSON reply. Useful from scripts,
PHP's `shell_exec` or Java's `ProcessBuilder`.

```
pulse call [--staff STAFF.csv] [--user NAME] [--pin PIN] [--mock ANSWERS.json] FILE FUNCTION [JSON]
```

| Argument | Meaning |
| :--- | :--- |
| `FUNCTION` | The api function's name |
| `JSON` | The arguments as a JSON object, or `-` to read them from standard input. Quantities are text such as `"16 kg"`. |
| `--staff`, `--user`, `--pin` | Sign in, for functions limited to roles |

```sh
pulse call dosing.pulse max_daily '{"weight": "16 kg"}'
```

On Windows Command Prompt, quote JSON with double quotes and escape the inner ones:
`pulse call dosing.pulse max_daily "{\"weight\": \"16 kg\"}"`.

Exits with 0 when the reply is OK and 2 otherwise.

## pulse new

Create a project folder with a `pulse.json` manifest and a starter `main.pulse`.

```
pulse new NAME
```

```sh
pulse new fever_clinic
pulse run fever_clinic/main.pulse
```

## pulse init

Make the current folder a Pulse project by creating `pulse.json`.

```
pulse init
```

## pulse install

Install libraries into `pulse_modules/` and record them in `pulse.json`. Every file is
checked against the registry's SHA-256 checksum, and every library is compiled and checked
before it is installed. See [Libraries](LIBRARIES.md).

```
pulse install [NAME | NAME@VERSION | FOLDER ...]
```

| Form | Installs |
| :--- | :--- |
| `pulse install` | Everything listed in `pulse.json` |
| `pulse install renal` | The latest version of `renal`, and the libraries it needs |
| `pulse install renal@1.0.0` | That exact version |
| `pulse install ./my_library` | A library from a folder |

## pulse remove

Remove installed libraries.

```
pulse remove NAME [NAME ...]
```

## pulse libs

List the installed libraries and those available in the registry.

```
pulse libs
```

## pulse lib new

Create a starter library (code, tests, README and `pulse-lib.json`). See
[writing a library](LIBRARIES.md#writing-a-library).

```
pulse lib new NAME [--description TEXT] [--dir FOLDER]
```

It goes in `libs/NAME/` of the current project unless you give `--dir`.

## pulse lib check

Check that a library is ready to install or publish: its manifest is valid, its main file
passes every Pulse check and only declares things, and every `*_test.pulse` file passes.
Exit code 0 when it is ready, 1 with the problems otherwise.

```
pulse lib check FOLDER
```

## pulse publish

Add a library version to a registry, so others can install it, and rebuild the registry's
`index.json`. A library that fails `pulse lib check` is refused, and so is a version that is
already published.

```
pulse publish FOLDER [--registry FOLDER]
```

The registry is `--registry`, else `PULSE_REGISTRY` (when it is a folder), else the
`registry/` folder of this Pulse installation.

## pulse retire

Retire one version of a library, or the whole library, in a registry. New installs skip it;
installing it by name still works, with a warning that shows the reason.

```
pulse retire NAME[@VERSION] --reason TEXT [--replacement NAME] [--registry FOLDER] [--undo]
```

| Option | Meaning |
| :--- | :--- |
| `NAME@VERSION` | one version; `NAME` alone retires every version |
| `--reason TEXT` | why (required), shown to people who try to install it |
| `--replacement NAME` | the library to use instead |
| `--undo` | un-retire it |

## pulse argon

Open the Argon IDE in your browser: a file tree, an editor that checks as you type, a live
simulator, a debugger, a Git panel, the coding agent, a terminal and the guide. See [Argon](ARGON.md). The `argon` command does the
same.

```
pulse argon [--port PORT] [--no-browser] [--app] [--install] [--uninstall] [FOLDER]
```

| Option | Meaning |
| :--- | :--- |
| `FOLDER` | The project folder to open (default: the current folder; with `--app` or `--install`, **Pulse Projects** in your home folder) |
| `--port PORT` | The port (default `7700`) |
| `--no-browser` | Don't try to open a browser; open the printed address yourself |
| `--install` | Add Argon to the desktop and app menu (Windows, macOS, Linux) or Termux:Widget. See [Argon as an app](get-started/install.md#argon-as-an-app). |
| `--uninstall` | Remove those icons (projects are kept) |
| `--app` | What the icon runs: open Argon in an app window, reuse the Argon already open for this folder, and stop five minutes after its window is closed |

## pulse agent

The Argon coding agent in the terminal: it plans, writes Pulse, checks every change, runs the
tests and previews, and then lets you accept or reject each changed file. See
[the coding agent](AGENT.md#in-the-terminal-pulse-agent).

```
pulse agent [TASK] [--provider NAME] [--model NAME] [--limit DOLLARS] [--auto] [--dir FOLDER]
```

```sh
export ANTHROPIC_API_KEY=sk-ant-...
pulse agent "Add a daily maximum check to dose.pulse" --limit 2
```

| Option | Meaning |
| :--- | :--- |
| `TASK` | What to build (asked if left out) |
| `--provider NAME` | The model service (default: the first with a key set) |
| `--model NAME` | The model (default for Claude: `claude-opus-5-5`) |
| `--limit DOLLARS` | Stop when it has spent this much |
| `--auto` | Apply changes that pass every Pulse check without asking |
| `--dir FOLDER` | The project folder (default: the current folder) |

## pulse debug

Run a program in the debugger: it pauses at breakpoints so you can look at variables and go
on line by line. See [the debugger](DEBUGGER.md) for the commands you type at each pause.

```
pulse debug FILE [-b LINE]... [--mock ANSWERS.json] [--json]
```

| Option | Meaning |
| :--- | :--- |
| `-b LINE`, `--break LINE` | Pause at this line. Give it several times for several lines. Without it, the debugger pauses on the first line. |
| `--mock ANSWERS.json` | Answer `consult()` from a file instead of the AI model |
| `--json` | Speak JSON lines instead of the terminal commands (used by Argon) |

Exit code 0 when the program finishes or you stop it, 1 when it has errors (nothing is run), 2
when it stops with an error while running.

## pulse lsp

Run the Pulse language server on standard input and output. Editors start it themselves to
show Pulse's errors, quick fixes, go to definition, find uses and rename. See
[Pulse in other editors](EDITORS.md).

```
pulse lsp
```

## pulse dap

Run the Pulse debug adapter (the Debug Adapter Protocol) on standard input and output. The VS
Code extension starts it when you press F5. See [the debugger](DEBUGGER.md).

```
pulse dap
```

## pulse version

Print the Pulse version, for example `pulse 2.21.0`. `pulse --version` does the same.

## `pulse build --target c`

Emit deterministic, zero-allocation C99 code from a verified `.pulse` file:

```bash
pulse build examples/engineering/infusion_pump.pulse --target c -o infusion_pump.c
```

To stdout, or with `-o` naming anything other than a `.c` file, the output is one file. With
`-o NAME.c` (v2.19) Pulse writes two: `NAME.h` with the statuses, types and prototypes behind an
include guard, and `NAME.c` with the code, which includes it. Either way the code needs only a C99 compiler: no `malloc`, no recursion, fixed-size
buffers. It compiles cleanly with `-std=c99 -pedantic -Wall -Wextra -Werror` on gcc and clang.

- **Every call returns a `pulse_status_t`:** `PULSE_OK`, `PULSE_ERR_INVALID_TRANSITION` (the event
  is not allowed from the current state), `PULSE_ERR_GUARD` (its `when` condition was false),
  `PULSE_ERR_FINAL_STATE` (the machine has finished), `PULSE_ERR_CONTRACT` (a `requires`,
  `ensures` or `invariant` failed; `out_msg` gets the reason), or `PULSE_ERR_LIMIT` (v2.19: a
  value outside a field's `limit`).
- **Numbers have fixed sizes (v2.19).** `int` is `int64_t`, other numbers `double`. An `int`
  field with a `limit` is stored in the smallest type that holds it (`int spo2 limit 0..100` is
  a `uint8_t`). Each assignment to a limited field in an event block is checked first; out of
  range returns `PULSE_ERR_LIMIT`, leaves the field as it was, and latches the safe state if the
  machine has one. (Pulse itself stops the program with `PhysiologicalLimit`.)
- **Safe state and watchdog (v2.19).** A machine with `safe alarm;` gets
  `<M>_fault(&m, "reason")`: it latches `alarm` from any state that is not final, sets
  `m.fault_reason` and calls the `alarm` hook. With `watchdog 2 s;` it also gets `<M>_feed(&m)`
  and `<M>_tick(&m, elapsed_ms)`; call `tick` from your timer and `feed` when the sensor answers.
  When the ticks since the last feed reach 2000 ms, the machine faults with "watchdog timeout".
  See `examples/engineering/patient_monitor.pulse`.
- **Each state machine** becomes a struct `<M>_t` with `<M>_init`, one function per event
  (`<M>_<event>(&m, params...)`), `<M>_is_final`, and its history in a ring buffer of the last
  `PULSE_HISTORY_CAP` (32) states: `<M>_history_at(&m, 0)` is the oldest kept.
- **`on enter` blocks become hooks** the device's own code provides: fill a `<M>_hooks_t` with
  one function per state (`on_enter_<state>`) and pass it to `<M>_set_hooks(&m, &hooks, ctx)`.
  Each hook is called after the machine has entered that state; leave an entry `NULL` (or set
  no table) to do nothing. The Pulse body of each block is shown above its hook as a comment,
  so the C side knows what it has to do (for example raise the alarm).
- Event bodies that assign the machine's own fields (`this.count = this.count + 1;`) are
  translated. Anything else is left as a `/* not translated */` comment with the Pulse line,
  for a person to write in C.

```c
#include "infusion_pump.h"   /* from: pulse build ... -o infusion_pump.c */

static void alarm(const struct Pump_s *pump, void *ctx) { (void)pump; (void)ctx; /* sound the buzzer */ }

int main(void) {
    Pump_t pump;
    Pump_hooks_t hooks = {0};
    hooks.on_enter_alarm = alarm;
    Pump_init(&pump);
    Pump_set_hooks(&pump, &hooks, NULL);
    if (Pump_start(&pump, 5.0) != PULSE_OK) { return 1; }   /* refused: the status says why */
    return 0;
}
```
