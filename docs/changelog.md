# Changelog

What changed in each version of Pulse, newest first. The detailed rules each version added are
in the [language specification](SPEC.md) (sections 9a to 9w).

## v2.25

- **MedGemma behind `consult()`, with no GPU.** Set `PULSE_MODEL_PROVIDER=medgemma` and
  `consult()` asks MedGemma 2 on the Hugging Face Space `pedrottic/medgemma-2` through its
  Gradio HTTP API. Nothing to install, so it runs in Termux too. `HF_TOKEN` (optional) gives you
  your own daily GPU time. Answers are pulled out of the reply as JSON, retried once if they
  can't be read, then type-checked and caged exactly as Claude's are. A used-up quota, a sleeping
  Space or an unreadable answer is a `ModelError` the program can catch. See
  [Agents and AI](guide/15-agents-and-ai.md#using-medgemma-free-and-without-a-gpu) and
  `examples/ai/medgemma/`.

## v2.24

- **ePart uses more of Pulse's safety features.** The alert level and the liquor are enums
  (`Level`, `Liquor`), so a typo such as `"dangr"` can't compile and every `match` on them must
  handle every value. The hospital number is its own ID type (`HospitalNumber`). A woman in labour
  is a state machine (in labour, then delivered or transferred, with `reopen` to put a mistake
  right), traced by a new requirement, `LABOUR_STATE`, and its test. The web page sends
  `change_state` events instead of free text. The records file is now `labour_ward.db`.
- **JSON can't set a machine's state.** A request or `from_json` that sends a `state` or
  `history` other than the starting one is refused with `DataError`: a machine's state changes
  only through its events, so every move is checked and recorded.

## v2.23

- **ePart is rewritten in object-oriented Pulse.** Each part of the partograph has its own
  reader class (progress, fetal heart, contractions, the mother, the observation schedule).
  They share a parent class, `Reader`, and follow one protocol, `ChartReader`, so `Partograph`
  runs them all the same way. `Ward` owns the records and the doctor calls, `Samples` holds the
  demo labours, and the api functions only hand each request on. The output, the tests, the
  trace and the web page are unchanged.
- **A list literal declared as `List<SomeProtocol>`** now takes the protocol as its element
  type: `List<ChartReader> readers = [new ProgressReader(), new FetalReader()];` is accepted
  even when those classes share a parent class that does not follow the protocol. A class that
  doesn't follow the protocol is still refused.

## v2.22

**ePart, a live electronic partograph, is now use case 4** and the largest example of Pulse in
a real clinical setting. See [Use cases](usecases.md#epart-a-live-chart-in-the-browser).

- The WHO modified partograph as a web page, with every decision made by the Pulse program
  behind it. Each assessment is read as part of the series: the alert and action lines, three
  abnormal fetal heart rates in a row, no progress with moulding 3+, oxytocin safety,
  pre-eclampsia, shock and sepsis, and overdue observations.
- Each finding says what was seen, what was expected and how far off it is. Each danger sign
  calls the obstetrician once, and the call stays open until an obstetrician acknowledges it.
- Eight requirements and five hazards, all traced; tests in `tests/test_epart.py`, and the
  same output on the Python interpreter and the Rust engine.
- **`pulse serve --web FOLDER`** serves your own pages at `/`. A `web/` folder next to the
  program is used when there is no `--web`. The page that tries every function moves to
  `/explorer`.
- The Pulse book has a chapter for ePart with a picture of the live chart.

## v2.21

**Ready for production serving.** See [Running Pulse in production](PRODUCTION.md).

- **`pulse serve --workers N`** runs N isolated copies of the program on one port. A worker that
  crashes is replaced, and `SIGTERM` stops them all cleanly.
- **HTTPS** with `--tls-cert` and `--tls-key`. Also new: **`GET /health`**, **`GET /metrics`**
  (Prometheus), and **`--log json`** (one line per request, without request values).
- Every `serve` option can come from the environment (`PULSE_PORT`, `PULSE_WORKERS`, ...).
  There is also a **Dockerfile**.
- **The audit trail is safe with many workers.** The file is locked while an entry is written.
  It also gets a **`TRAIL.head`** file: copy it elsewhere, and `pulse audit --verify TRAIL --head
  COPY` will find lines cut off the end.
- **Hardening.** Requests must arrive within 30 s, a negative or oversized `Content-Length` is
  refused, and an unexpected error answers 500 without stopping the worker. The listen queue
  is now 128. The new `tests/test_production.py` sends 60 requests at once to 3 workers and junk
  requests to the server. A bug hunt over 3,000 altered programs found nothing.
- **`tools/bench.py`** times the patient monitor on Python, Rust and compiled C.
- **Review fixes.** With `--store`, each worker reloads the dose history before a call, so dose
  limits hold across workers; without a store, a program that records doses runs on one worker.
  The `TRAIL.head` write is inside the lock. `SIGTERM` lets the request in hand finish.
  `/metrics` sums all workers. The Docker health check works with HTTPS.
- **Second review.** Dose calls are found in the parsed program, imported libraries included.
  Each call that gives or counts doses holds the records' write lock (PostgreSQL: an advisory
  lock) from reading the history to saving, so two workers or computers can't both pass a limit.
  Only the api functions that reach a dose call (agent constraints included) take the lock;
  every call still reloads the history, so FHIR exports see all doses.
  The Docker probe, `python -m pulse.health`, tries HTTPS then HTTP.

## v2.20

**Medical-safety review.** Your list of Rust-style and medical-DSL features, checked against
what Pulse already has. Only the missing ones were added, so nothing overlaps or conflicts.

- **Identifier types.** `type PatientId = Text;` and `type DrugCode = Text;` are text that
  never mix: passing a drug code where a patient ID is expected is a `NominalTypeError` before
  the program runs. The backend example now uses `HospitalNumber` and `DrugCode`.
- **Effects in `pulse audit`.** Each function's effects (reads or writes records, gives
  treatment, asks an AI model, uses the network, raises alerts, ...) are worked out from the
  code, including through the functions it calls, and listed for review.
- **Versioned audit entries.** Every entry in a `--audit` trail now records the Pulse version and
  the SHA-256 of the program that made the decision.
- **UCUM spellings.** `250 ug`, `37.2 Cel`, `6 wk` and `3 mo` are accepted as written.

Already in Pulse, so not added again: units with dimension checks (§4), nominal clinical types,
enums and state machines, no stored null, exhaustive `switch`/`match`, catchable errors, field
`limit` ranges, contracts, roles, PHI taint, declared AI tools, and the tamper-evident trail.
Left out on purpose: required explicit `mg`/`mcg` conversion (Pulse converts exactly within a
dimension and refuses bare numbers, so the mix-up can't happen), ownership and borrowing and
thread-safety traits (Pulse programs are single-threaded and the C target never allocates), and
an `unsafe` keyword (device code stays behind the C hooks, outside Pulse).

## v2.19

**Device firmware.** Pillar 3 of the roadmap: one Pulse machine, three engines that agree.

- **`safe alarm;`** makes `alarm` a latched safe state and gives the machine `fault(reason)`:
  from any running state it goes to `alarm`, records why in `fault_reason`, and nothing leaves it.
- **`watchdog 2 s;`** adds `feed()` and `tick(ms)`: if the ticks since the last feed reach 2 s,
  the machine faults with "watchdog timeout".
- **`pulse build --target c -o monitor.c`** now writes `monitor.h` (types, statuses, prototypes,
  include guard) and `monitor.c`. To stdout it is still one file.
- **Fixed-width, bounded numbers in C.** `int` is `int64_t`; an `int` field with a `limit` is
  stored in the smallest fixed-width type that fits (`int heart_rate limit 0..300` is a
  `uint16_t`), and every assignment to a limited field is range-checked. Out of range returns the
  new `PULSE_ERR_LIMIT` and latches the safe state. New C functions: `<M>_fault`, `<M>_feed`,
  `<M>_tick(self, elapsed_ms)`.
- New example `examples/engineering/patient_monitor.pulse`: a bedside monitor's alarm
  controller with requirements and hazards, a 2 s sensor watchdog, critical-vitals latching and
  3 tests.
- `tests/test_firmware.py` runs one scenario on the Python interpreter, the Rust engine and the
  compiled C (gcc and clang, `-std=c99 -pedantic -Wall -Wextra -Werror`, no heap) and checks
  that all three print the same lines, alerts included.
- Classes Pulse adds itself (such as `Alert`) are no longer emitted into the C.

## v2.18

**AI agents in a deterministic safety cage.** Pillar 1 of the roadmap: the model only suggests;
Pulse decides, and every path is known before the program runs.

- **Declared tools.** An agent lists the tools it may give a model once: `uses news2;`. A
  `consult(..., tools: [...])` that offers anything else is a `SafetyCage` error, and
  `pulse audit` lists each agent's tools. **Upgrading:** an agent that already offers tools needs
  one `uses` line (the fever and claims examples show it).
- **A slow or failing model is an ordinary error.** `PULSE_MODEL_TIMEOUT` (default 60 s) bounds
  every model call; a timeout, an unusable answer or a service error is a catchable
  `ModelError`. Mock files can now fail on purpose (`{"error": "timeout"}`) to test this.
- **`pulse run --audit TRAIL.jsonl`** writes the run's audit log (prompts and answers, tool calls,
  proposals and their constraints, alerts, state changes) to the same tamper-evident file
  format as `pulse serve --audit`.
- New example `examples/ai/triage/`: an emergency triage assistant. The model sees only
  de-identified vital signs and may call only the NEWS2 tool. A constraint stops it under-triaging
  red-flag patients, and a state machine sends each case to `proposed`, `refused` (blocked by a
  constraint) or `escalated` (the model failed). Mock answers for all three outcomes are included.
- `tests/test_ai_cage.py` runs all three outcomes on both engines with identical output, and also
  checks declared tools, PHI in prompts, timeouts and the audit trail.

## v2.17

**Hospital backends you can audit.** Pillar 2 of the roadmap: catch clinical, privacy and
data-integrity bugs before a hospital server runs the code, and keep a record no one can quietly
change.

- **`pulse serve --audit TRAIL.jsonl`** appends every api call and answer to a JSON Lines file:
  who called which function, the HTTP status, and for a refusal the error kind and message.
  Each entry is chained to the one before by SHA-256, and a restart continues the chain.
- **`pulse audit --verify TRAIL.jsonl`** finds any entry that was edited, deleted, moved or
  inserted (exit code 2), and the server refuses to append to an altered file.
- A broken `requires`/`ensures` in an api function (and a value outside a `limit`) now answers
  **HTTP 422** `ContractViolation` instead of 400, so a ward system can tell a clinical refusal
  from bad input.
- New example `examples/backend/med_orders.pulse`: gentamicin dosing adjusted for kidney
  function, infusion rates under the pump's limit, prescriber-only orders without patient
  identity, and staff-only ward labels, with requirements, hazards and tests.
- `tests/test_backend.py` shows that each unsafe change to it fails `pulse check`: a volume in
  mg, kg passed where mg/kg is meant, a name in a public reply, an order, a log line, `print`
  or an AI prompt. It also checks the 422 answers, the roles, and that every kind of change to
  the trail is found.
- The trail records each call before it runs (503 and nothing done if it can't be written),
  never copies request values into refusal entries (they may be patient data), and, with
  `PULSE_AUDIT_KEY` set in the environment, chains entries with HMAC-SHA256 so the file can't be
  re-chained by someone without the key.

## v2.16

**C for devices, and the whole of Argon in the browser.**

- **`pulse build --target c`** turns a verified `.pulse` file into one C99 file with no
  `malloc` and no recursion, for the microcontroller inside a device (an infusion pump, a
  monitor). It compiles with `-std=c99 -pedantic -Wall -Wextra -Werror` on gcc and clang.
  - Every event returns a status: `PULSE_ERR_INVALID_TRANSITION`, `PULSE_ERR_GUARD`,
    `PULSE_ERR_FINAL_STATE` or `PULSE_ERR_CONTRACT`. A finished machine refuses every event,
    `*` events included.
  - `on enter` blocks become hooks the device's code fills in (`<M>_hooks_t`,
    `<M>_set_hooks`), each with the Pulse block shown above it. A missing hook does nothing.
  - The last 32 states are kept in a ring buffer (`<M>_history_at`).
  - `tests/test_c_target.py` compiles the C and runs it against the same events in Pulse:
    no final state, a refused transition, a failed guard, the ring buffer going round, and
    the contracts. It skips the compile when no C compiler is installed.
- **Argon in the browser has every button Argon has on a computer.** Pulse now runs in a
  background worker, so the page never freezes.
  - **AI and Agents** work with your own key: press **Set key**. The key stays in the browser
    (for the tab, or on the device if you tick Remember) and goes only to the model service.
    Claude is called over plain HTTPS, which also works on a computer without the Anthropic
    SDK. The agent waits for each answer without blocking the page; an approval comes back
    to it as a message.
  - **Terminal** is a Pulse console (`pulse run`, `test`, `check`, `fmt`, `doc`, `ls`, `cat`).
  - **Preview** lists a program's api functions and calls them inside the page.
  - **Git** and the step **Debugger** stay visible and say why they need a computer.
  - `web/test_web.cjs` checks all of it in Chromium, with a stand-in for the model service.

## v2.15

**Pulse Notes, the Pulse book.** One downloadable PDF with the whole language, Argon and the
use cases, laid out like the "notes" books programmers use for Java and PHP: a contents page
with page numbers, numbered chapters and sections, and every example followed by its output.

- Part I is the guide (chapter numbers kept, so "see chapter 11" still means chapter 11).
  Part II is Argon: a new guided tour with pictures of the real Argon (`docs/book/argon-tour.md`),
  then the Argon, debugger and agent manuals. Part III has each use case with what it prints,
  its tests and its full source. The appendices are the command-line, install and library
  references.
- `python tools/build_book.py` builds it: the screenshots are taken from a running Argon, the
  PDF is printed by Chromium, and the contents and the PDF bookmarks get each section's page.
- GitHub builds it on every push and publishes it with Argon in the browser at
  https://joysilas389.github.io/Pulse-Lang/pulse-notes.pdf, so anything new in Pulse or Argon is
  in the next copy. The README links to it.
- The examples in `docs/book/` are checked by `tools/guide_check.py` and `tools/engine_check.py`
  like the rest of the docs; `tests/test_book.py` checks the book's structure.

## v2.14

**Bug sweep.** Every example program was altered automatically tens of thousands of times
(names swapped, numbers and units changed, symbols removed), and each result was checked and
run on both engines. Everything found is fixed and has a test (`tests/test_bugsweep.py`):

- A built-in function's name used without brackets (`echo doses_given;`) is now an error
  before running; it used to crash with `KeyError`.
- Class field defaults and `limit` bounds are checked like any other code (unknown names,
  wrong units).
- `private private` in a class no longer freezes the checker.
- No more crashes in the checker on `date()` with nothing inside, a unit power such as
  `m^0.3`, or overlapping open-ended `match` bands.
- A function that calls itself too often stops with `RecursionLimit` at 200 nested calls on
  both engines (Python used to crash), and `round(x, digits)` takes 0 to 15 digits.
- Numbers are shown without float noise (`1000088 percent`, not `1e+06 percent`), in output
  and in JSON, identically on both engines.
- Text patterns follow one rule set on both engines: a `{` must start a count like `{2}`,
  counts stop at 1000, and `$N` in `replace_all` must name a group that exists.
- Invalid JSON gives the same message on both engines.
- If Pulse itself ever fails, the message says it is a bug in Pulse, not a Python traceback.
- Browser Argon: Run and Test show `test.pulse`, not the browser's inner folder; the "no
  tests" message shows a test you can copy.
- The coding friend explains the new messages (built-in names, recursion, patterns).

## v2.13

**The coding friend**: help with every error, in plain words, in Argon and the terminal.

- Each error in Argon has a **💡 Explain** button: what happened on that line, why Pulse
  stops it (usually the patient-safety reason), what Pulse expects with a wrong and a right
  example, and **Fix it for me** when the fix is certain. It also appears under a Run or
  Test that failed, in the simulator, and on the status bar's error note (handy on a
  phone). F1 opens it.
- Certain fixes: a misspelt name, a unit spelt `seconds`/`ml`/`celsius` and the like, a bare
  number compared with a quantity (`4000` becomes `4000 mg`), a missing `)` or `}`, `=`
  where `==` was meant, a number in quotes, a constant that is changed, and one of Pulse's
  own words used as a name (renamed everywhere in the function). Anything that needs a
  decision is explained, not guessed.
- Works without AI or internet, so it is the same in the browser. On a computer with an AI
  key, **Ask the AI to fix it** hands the error to the AI in the editor.
- `pulse explain FILE` prints the same help; `--fix` applies the certain fixes (the old file
  is kept as `FILE.bak`).
- Clearer message when one of Pulse's own words names a parameter:
  `'type' is one of Pulse's own words, so it can't name a parameter`.

## v2.12.1

- Browser Argon: the live simulator works (it ran in a separate process, which browsers
  don't have; it now runs inside the page). GitHub's real-browser test now checks it.

## v2.12

**Use cases**: complete medical programs written only in Pulse, in `examples/usecases/`
and listed in [Use cases](usecases.md). Each states its requirements and hazards, passes its
tests and `pulse trace`, and gives the same output on both engines:

- a paediatric emergency department (triage, sepsis screen, weight-based doses, a timed
  sepsis bundle);
- medication safety (allergies, interactions, kidney function, daily limits, an AI dose
  suggestion with a nurse's sign-off, an audit log);
- a laboratory results interface (HL7 v2 messages and acknowledgements, right patient, strict
  units, critical limits, a call-back escalated after 30 minutes).

State machines now take `satisfies` too: `machine Bundle satisfies BUNDLE_ORDER { ... }`.

## v2.11

**Argon in your browser**, at [joysilas389.github.io/Pulse-Lang/](https://joysilas389.github.io/Pulse-Lang/):

- The real Pulse (checker, interpreter, libraries and the guide) runs inside the page with
  Pyodide (Python compiled to WebAssembly). Nothing to install, and nothing you type leaves
  the device.
- Edit, check as you type, run, test, the simulator, libraries and the docs work as in
  Argon on your computer. Files are kept in the browser (IndexedDB).
- Works offline after the first visit, and can be installed as an app from the browser.
- The terminal, Git, the preview, the agent, the AI in the editor and saved records need a
  computer; their buttons are hidden and the reason is given.
- GitHub builds the site, tests it in a real Chromium on every push (Pulse loads, a program
  runs, the checker and tests work, files survive a reload), and publishes it to GitHub
  Pages from `main`. Pyodide comes from its official npm package, pinned and checked
  against its SHA-512.

## v2.10

Requirements, hazards and traceability, the evidence that standards such as IEC 62304 ask
for, kept in the code and checked before anything runs:

- **`requirement`** names something the software must do, with a risk (`low`, `medium`,
  `high`) and an optional `source`.
- **`hazard`** names a danger, with a severity (`minor`, `serious`, `critical`), and the
  requirements it is **`mitigated by`**.
- **`satisfies`** on a function, method, agent function or class, and **`verifies`** on a
  test, link the code and the tests to the requirements.
- **`TraceError`**: a requirement without code or without a test, a hazard without a
  mitigation, or a critical hazard controlled only by low-risk requirements stops the
  program before it runs. Misspelt names get a suggestion.
- **`pulse trace`** runs the tests and prints the traceability matrix (`--md` writes it as
  Markdown for an auditor). A failing test marks its requirement NOT VERIFIED and its
  hazards NOT CONTROLLED, with exit code 2 for build servers.
- Guide chapter 31, `examples/engineering/traced_dosing.pulse`, highlighting in Argon and
  VS Code. The words stay usable as ordinary names.

## v2.9

Argon as an app:

- **`pulse argon --install`** adds an Argon icon on Windows (desktop and Start menu), macOS
  (Applications and Launchpad), Linux (app menu and desktop) and Android (Termux:Widget). No
  administrator rights are needed; `pulse argon --uninstall` removes it.
- **The icon opens Argon in its own window** (an app window where Chrome, Edge, Brave or
  Chromium is installed), on a **Pulse Projects** folder made for you. There is no command
  window and no address to copy.
- **One Argon per folder.** Clicking the icon again shows the Argon already running. Argon
  stops by itself five minutes after its window is closed.
- **Install guide** for each system: [Argon as an app](get-started/install.md#argon-as-an-app).

## v2.8.2

- **The checker is split into parts.** The 164 KB `pulse/checker.py` is now the
  `pulse/checker/` package: one file each for declarations, typing, units, privacy, contracts,
  `match`, statements, expressions and calls, so each can be reviewed on its own
  (`pulse/checker/README.md` lists them). The code was moved without changes: every line of
  the old file is in the new ones, and every test, guide example and engine comparison gives
  the same result.

## v2.8.1

Fixes from an outside review of the code:

- **Argon refuses other websites.** Besides the secret token and the localhost check, an API
  request made by a web page must now come from Argon's own page (its `Origin`), so another
  site can't use Argon even if it somehow learnt the token. Tests check that such requests
  get `403`.
- **Stricter engine check.** CI now runs `engine_check --strict`: a program the Rust engine
  can't run fails the build, as well as any difference between the engines (333 of 333
  agree today). [The engine page](ENGINE.md#parity-matrix) has a table of what runs where.
- **No binaries in Git.** The old VS Code extension file is gone from the repository. A
  release workflow builds it and attaches it, with its SHA-256, to each GitHub Release.

## v2.8

Pages built with [Bootstrap 5](https://getbootstrap.com/):

- **`pulse app` pages** are rebuilt with Bootstrap 5.3: a navigation bar, cards for the
  output and each question, units beside their boxes, *private* badges on confidential
  fields, list buttons for `choose` and `pick`, and large Approve / Reject buttons for
  `confirm`. They fit a phone screen.
- **`pulse serve` has a page for people.** Opening the address in a browser shows every api
  function with its inputs, roles and a **Call** button; programs still get JSON.
- **Argon's Preview** shows these pages for both kinds of program, and uses a `staff.csv`
  next to the file so staff-only functions can be tried.
- **Offline and locked down.** Bootstrap is kept inside Pulse (checked against the official
  release), so nothing is loaded from the internet. Pages send a strict
  Content-Security-Policy that allows only Pulse's own scripts and styles.

## v2.7

Engineering for software that must not fail. Six additions, each checked before the program
runs and each running identically on the Python and Rust engines:

- **`match` with proven bands.** A `match` expression for values, ranges (`9 bpm ..< 12 bpm`)
  and comparisons (`>= 25 bpm`). Pulse proves that number bands have no gaps and no overlaps,
  naming the first gap with an example value (what does a respiratory rate of 11.5 score?),
  and that enum matches handle every value. A field's `limit` shrinks what must be covered.
  Scoring tables such as NEWS2 become tables (guide chapter 25).
- **Contracts.** `requires` and `ensures` on functions and methods (`result` is the return
  value), and `invariant` on classes, inherited by subclasses. A broken contract stops with
  `ContractViolation`; calls with literal arguments are checked before running (chapter 26).
- **State machines.** `machine` declares states, final states, events with guards, blocks and
  `on enter` hooks. Pulse rejects unreachable states and dead ends; impossible moves are a
  catchable `TransitionError`; every move is in the audit log; `match` on the state is checked
  for every state (chapter 27).
- **Your own units.** `unit gtt = 0.05 mL;` and `unit tablet;` (a new kind of count that never
  mixes with anything else), usable in importing files (chapter 28).
- **`retry`** with `every` and exponential `backoff`, and an `else` fallback, for unreliable
  services; safety stops are never retried (chapter 29).
- **Pipelines.** `readings |> .filter(...) |> sum |> round(1)` (chapter 29).
- **Guide.** Six new chapters (25 to 30), ending with an early-warning system that uses
  everything, with tests; a reference page (`docs/reference/engineering.md`); new entries in
  the cheat sheet and error reference; `examples/engineering/`.
## v2.6

- **AI in the editor.** Select code and press Ctrl+K (or **✦ AI**) to ask for a change; Pulse
  checks the whole file with the change before you see it, asks the model again if it brought
  new errors, and you accept or reject the diff. Suggestions as you type, in grey, taken with
  Tab (or a button on phones); off until you switch them on.
- **Preview.** Run the open file as a real web page (`pulse app`) or API (`pulse serve`)
  beside the code, fill in its forms or call its functions. The agent can preview too: it
  starts the real server in its private copy, with no AI keys, and uses it like a person.
- **Spending.** Every model call is counted. Each agent shows its dollars and tokens, stops at
  a spending limit you set ($1 by default) and asks before going on. Prices for Claude are
  built in; set `PULSE_AGENT_PRICE` for other services.
- **pulse agent.** The coding agent in the terminal, without a browser: approvals, review of
  each changed file, follow-ups and the spending limit.
- The Agent Manager shows `code` in the agents' last words properly.

## v2.5

- **Agent Manager.** Run up to 8 coding agents at once, each in its own private copy of the
  project. The **Agents** button shows how many things wait for you; the manager lists every
  approval and review from all agents in one place, warns when two agents changed the same
  file, and shows each agent's state, plan progress and last words (`docs/AGENT.md`).
- **Write project knowledge.** One button creates and opens `PULSE.md`, the notes every agent
  reads at the start; agents suggest lines to add when they learn something about the project.

## v2.4

- **Coding agent in Argon.** An AI agent that writes Pulse, and only Pulse, in a private copy
  of the project. Every file it writes is checked by Pulse at once; it runs tests, the safe
  simulator and the debugger; it keeps a plan you can comment on; you accept or reject each
  changed file as a diff, or let it apply changes that pass every check; it ends with a
  walkthrough (`docs/AGENT.md`).
- **Any model.** Claude (through the Anthropic SDK), OpenAI, Gemini, OpenRouter, Groq,
  DeepSeek, Mistral, Together, any OpenAI-compatible address, and models on your own device
  with Ollama or LM Studio. Keys are read from the environment only and never reach the page.
- **The life of a library.** `pulse lib new` makes a starter library, `pulse lib check` checks
  it (compiles, declares only, tests pass), `pulse publish` adds a version to a registry, and
  `pulse retire` stops new installs of a version or a whole library, with a reason and a
  replacement. Installs skip retired versions; `pulse libs` marks them. The agent can do all
  of this, asking before it installs, uninstalls, publishes or retires.
- **Project knowledge.** A `PULSE.md` (or `AGENTS.md`) in the project tells the agent your
  rules at the start of every session.

## v2.3

- **Go to definition, find uses and rename.** Pulse now knows what every name refers to,
  following its real scoping rules, across files and libraries. Rename changes every use in
  every file and is compiled first, so it can't break a program.
- **Quick fixes.** Errors that know their fix can be fixed with one tap: misspelt units and
  names, patient data printed without `pseudonymize`, records passed to agents, constraints
  without `because`, missing `switch` cases, wrong LOINC and SNOMED check digits, ICD-10 and
  ICD-11 mix-ups, and missing sign-off roles.
- **Debugger.** Breakpoints, next, step into, step out, pause, the call stack, variables and
  checking a value, in Argon, VS Code (`pulse dap`) and the terminal (`pulse debug`).
  Confidential values stay hidden while debugging (`docs/DEBUGGER.md`).
- **Language server.** `pulse lsp` gives VS Code, Neovim, Helix, Emacs and any other LSP
  editor Pulse's errors, quick fixes, navigation, rename, hover, completion, outline and
  formatting (`docs/EDITORS.md`).
- **VS Code extension** in `editors/vscode`: colours, the language server, the debugger and
  Run, Check, Test and Debug commands (`pulse-lang-2.3.0.vsix`).
- **Argon:** F12 or Ctrl+click go to definition, Shift+F12 find uses, F2 rename, Ctrl+. and
  **Fix** buttons for quick fixes, a **Debug** button and window with breakpoints in the
  margin, a **Git** panel (status, diffs, stage, commit, push, pull, recent commits), and a
  **...** key on phones for all of these.

## v2.2.1

- **Documentation.** A new documentation set modelled on large language projects: an install.
  guide for Windows, macOS, Linux and Android, a quickstart, a language reference, a built-in
  function reference (signature, parameters, returns, errors and a tested example for every
  built-in), a command-line reference and this changelog. Every example in the documentation is
  run by `tools/guide_check.py`.
- **README** Rewritten with installation steps for each operating system.
- **Windows.** Library checksums no longer break on Windows line endings (`.gitattributes`),.
  imports work across drives, and the test suite passes on Windows in CI.
- **Fix:** a program that used `load_fhir` or `export_fhir` without `consult()` stopped with
  `fhir_load without the host bridge` on the Rust engine. It now runs.
- **Fix:** `consult()` without an API key now says how to set one, or how to test offline with
  `--mock`.

## v2.2

- **Everything on Rust.** Agents and the safety cage, the audit log, events, departments and text tools run on the Rust engine; the AI model, forms, records and web requests are reached through a small bridge to Python; all 188 sample programs give the same output on both engines (`docs/ENGINE.md`).

## v2.1

- **Tools.** The Rust engine runs by default once built; `pulse fmt` tidies code without changing its meaning; `pulse repl` tries Pulse line by line with every safety check; Argon shows the type, units and patient-data status of the word at the cursor.

## v2.0

- **Rust engine.** `pulse run --engine rust` runs checked programs on a bytecode virtual machine written in Rust, about 37 times faster on loops and recursion; the same output and errors as the Python engine, which still checks every program first and runs anything the Rust engine can't yet (`docs/ENGINE.md`).

## v1.15

- **Data and exchange libraries.** `stats` (intervals, t, chi-square, Fisher, Kaplan-Meier), `epi` (risk and odds ratios, diagnostic accuracy, rates, epidemiological weeks), `hl7` (v2 messages, OBX, ACK), `fhir` (R4 resources and checked Bundles), `omop` (CDM CSV rows), `openehr` (FLAT compositions), `dicom` (header de-identification), `dhis2` (periods and data value sets); each formula lives in one library and the others import it.

## v1.14.1

- **Hardening.** `declassify(result, reason:)` and `pulse audit`; genotypes stay confidential; Pulse's own random generator (same randomisation on every platform); hash-chained eCRF audit trail; signed agent sign-offs; exact Hardy-Weinberg test; full RECIST 1.1; `CLINICAL_DISCLAIMER.md` and `SECURITY.md`.

## v1.14

- **Bioinformatics libraries.** `sequence` (DNA/RNA/protein, translation, FASTA), `genomics` (regions, HGVS, coverage, FASTQ), `variants` (VCF, zygosity, Hardy-Weinberg, ACMG), `pharmacogenomics` (CYP2D6, CYP2C19, CYP2B6, TPMT, DPYD with CPIC-style advice); report in `examples/genomics/`.

## v1.13

- **Clinical trial libraries.** `trials` (randomisation, visit windows, eligibility), `ecrf` (OpenClinica-style forms, queries, CDISC ODM), `safety` (CTCAE, ICH E2A, WHO-UMC, SUSAR deadlines, MedDRA codes), `cdisc` (SDTM DM/AE/VS/LB/CM, ADaM ADSL, Dataset-JSON 1.1), `standardize` (data standardization agents: rules first, then an AI agent inside the safety cage); pipeline in `examples/clinical-trial/`.

## v1.12

- **Clinical care libraries.** `growth` (WHO z-scores, MUAC, SAM/MAM), `maternal` (dates, ANC checks, pre-eclampsia, partograph, PPH), `meds` (dose times, dispensing, interactions, reconciliation), `oncology` (TNM, carboplatin, RECIST), `fluids` 1.1 (WHO plans A/B/C, Parkland); libraries reuse each other instead of repeating formulas; working tools in `examples/clinical-tools/`.

## v1.11

- **Foundation libraries.** `pulse install renal vitals scores dosing labs terminology`: eGFR and CKD/AKI stages, NEWS2 and children's normal ranges, bedside scores (CURB-65, CHA2DS2-VASc, Child-Pugh, MELD...), dose and infusion maths, lab flags and SI conversion, ICD-11/ICD-10/LOINC/SNOMED helpers (`docs/LIBRARIES.md`). Argon drops down fields, actions and library functions when you type a dot (v1.10.1).

## v1.10.1

- **Argon dot completion.** Argon drops down fields, actions and library functions when you.
  type a dot.

## v1.10

- **The Pulse guide.** A beginner's guide in 25 chapters, with every example checked.
- **ICD-11** Codes as a type, with post-coordination.
- **`super` / `parent::`** To call a parent class's method.
- Rounding of halves away from zero in `round` and `format`.

## v1.9.1 and v1.9.2

- Argon: a Run window, a clean terminal, and Copy buttons.

## v1.9

- **Argon IDE and libraries.** `argon` opens the Pulse IDE in your browser: project files, editor with Pulse colours, errors underlined as you type, a live simulator (output, variables with confidential values hidden, alerts, doses, files, audit; nothing real is written or sent), terminal, problems, outline, safety doc, phone layout. `pulse install fluids` / `import fluids;` with checksum-verified, compiler-checked libraries: `fluids`, `gcs`, `bmi` (`docs/ARGON.md`, `docs/LIBRARIES.md`).

## v1.8

- **PostgreSQL.** `records("postgres://pulse@host/clinic", encrypted: true)` for several computers sharing one database: password only from `PULSE_DB_PASSWORD` (`SecretInCode` otherwise), TLS required to other computers, names encrypted before they leave Pulse, safe with many writers; optional `pip install pg8000` (`docs/POSTGRES.md`, `examples/postgres/shared_clinic.pulse`).

## v1.7

- **Language topics II.** Protocols (`interface`/`implements` also work), `private`/`protected`, default parameters, recursion, lambdas (`ward.filter(c -> c.temperature >= 38 degC)`), `Set` and triage `Queue`, patterns (`matches`, `find_all`, `replace_all`), `format(x, decimals:)`, `"Temp: " + t` joining, audited `random_int`/`shuffle` (never in agents), `log()`, `http_get`/`http_post`, HL7 v2 (`hl7_field(msg, "OBX-5")`), doc comments and `pulse doc` safety summaries (`examples/v17/sepsis_unit.pulse`).

## v1.6

- **EHR records.** `import ehr;` gives Patient, Encounter, VitalSigns, Problem (ICD-10), Allergy (with drug families), MedicationOrder, LabResult (LOINC) and more; `records("clinic.db", encrypted: true)` encrypts every record with `PULSE_DB_KEY` and detects tampering; `versions_of(record)` (`examples/ehr/clinic_ehr.pulse`).

## v1.5

- **Events and alerts.** `on reading(Reading r, List<Reading> before) when r.spo2 < 92 percent { alert(...) }`, `emit reading(r)`; keyed alerts don't repeat until cleared (alarm fatigue), no names in alerts (`examples/monitor/picu_monitor.pulse`).

## v1.4

- **Hospital departments.** `department Paediatrics { staff "Doctor"; agents SepsisAgent; }`; `refer`, `inbox`, `accept`, `complete`, `handover`, `responsible`: patients move between departments with role checks, saved and audited; agents ask other departments' agents (`examples/hospital/hospital.pulse`).

## v1.3

- **Language topics, medical style.** `const`, `enum Triage { ... }`, `switch` that must cover every triage level, `Date` with ages in days, months and years, `ICD10`/`LOINC`/`SNOMED` code types with check digits, and `test "..." { assert ...; }` blocks run by `pulse test` (`examples/topics/`, guide in `docs/TOPICS.md`).

## v1.2

- **Works with PHP and Java.** `api function chart(String id): Child for "Doctor" { }`; `pulse serve` answers JSON over HTTP, `pulse call` runs one call from a script; inputs unit- and limit-checked, names only to signed-in staff (`examples/api/`, with `client.php` and `Client.java`).

## v1.1

- **Everyday tools.** Text (`trim`, `split`, `replace`, `substring`, ...), list (`sort`, `insert`, `slice`, `join`, ...) and map tools; `sum`, `range`, `sqrt`, `pow`, `number()`; files with `read_text`/`write_text`; JSON with `to_json`, `from_json(text, as: List<Child>)`, `read_json`, `write_json`, unit- and limit-checked (`examples/tools/handover.pulse`).

## v1.0

- **Java / PHP style.** `int x = 5;`, `function f(Child $c): mg { }`, `String name;` fields, `&&` `||` `!`, `for (int i = 0; i < n; i++)`, `foreach ($xs as $x)`, `x++`, `x += 1`, `c ? a : b`, `new`, `this`, `null`, `echo`, `elseif`, optional `;`. Old style still works, and both can be mixed (`examples/java_style/fever_ward.pulse`).
- **try / catch / throw.** Handle data and model errors; safety stops can never be caught.

## v0.9

- **Saved records.** `records("ward.db")`, `save(child)`, `find(Child)`: versions kept, doses and audit log saved across runs; one run is one transaction.
- **Roles and consent.** `signoff by "Nurse", "Doctor"` in an agent; staff sign in to `pulse app --staff staff.csv`; patients without AI consent are never sent to the model.
- **Mini EHR.** `examples/ehr/ward.pulse`: admit children, add nurses' notes, fever medicine with schedules across days, and charts, as a phone app with sign-in.

## v0.8

- **Medical language.** `redact(note)` removes names, phones, dates and IDs from free text; `extract(note, as: Vitals)` reads "T 38.9C, HR 140, SpO2 91%" into unit-checked fields; `mentions(note, "fever")` knows "no fever" means absent.
- **AI reads notes into records.** `consult("Read: {note}", expect: Findings)` returns a whole checked object, and constraints can compare it with Pulse's own reading.
- **Beyond medication.** `examples/clinic/`: ETAT triage from nurses' notes, lab results from FHIR with critical-value rules, and a diagnosis team where Records, Paediatrics, Infectious Diseases and Laboratory agents work together.

## v0.7

- **FHIR hospital records.** `load_fhir(Child, from: "ward.json")` reads Patients and their latest Observations (LOINC codes, UCUM units such as lb and °F converted); `export_fhir(to: "doses.json")` saves given doses as MedicationAdministration (`examples/fever/ward_fhir.pulse`).
- **Insurance claims audit.** Claims load from FHIR with money units (`GHS`, `USD`, ... never mix); an agent reviews each claim with a tariff tool, and rules block paying for medicine never recorded as given (`examples/claims/`).

## v0.6

- **Dose schedules.** `wait(6 hours)`, `now()`; constraints can use `doses_given(c, within: 4 hours)` and `total_given(c, within: 24 hours)`, so "every 4 hours, at most 4 a day" is enforced.
- **Data from files.** `load(Child, from: "children.csv")`: every row gets the same unit, limit and PHI checks as code.
- **Agents that look things up.** `consult(..., tools: [formulary, max_daily])`: Claude can call your deterministic actions; tools can never receive patient records.
- **App screen.** `form(Child)` and `confirm(p, role: "Nurse")`, run in the terminal or as a phone web page with `pulse app file.pulse` (`examples/fever/fever_app.pulse`).

## v0.5 and earlier

The first prototype: the core of the language.

- **Dot-notation OOP (`class`, `inherits`, `action`, `self`).** Working.
- **Compile-time dimensional units (`kg * mg/kg -> mg`, `mg/mL`, `mmol/L`, `mmHg`, `bpm`, `IU`, ...).** Working, with automatic conversion within a dimension (`0.5 g + 250 mg`)
- **Nominal clinical types (`type SystolicBP = mmHg`).** Working. `SystolicBP > DiastolicBP` is rejected; `.to(mmHg)` is the explicit escape hatch.
- **Physiological `limit`s on fields.** Checked at compile time for literals and at runtime for computed values.
- **`confidential` PHI taint tracking.** Working: direct, through variables, lists, loops, function parameters and return values, methods, inheritance/upcasts, and implicit flows (`if p.hiv_status { print(...) }`).
- **`.deidentify(standard: ...)`, `Deidentified<T>`.** Working (removes `confidential` fields; reading one afterwards is a compile error).
- **`pseudonymize(x)`.** Keyed HMAC-SHA256 token; set `PULSE_PSEUDONYM_KEY`.
- **`agent` + `constraint` safety cage.** Working: agents only accept de-identified data, every output must carry `because "..."` (reasoning trace), every output type must be guarded by a constraint, failing constraints block the proposal.
- **Human-in-the-loop sign-off.** `signoff(p, by: "...")` then `administer(p)`; a blocked or unsigned proposal is refused.
- **Hash-chained audit log.** Every field update, de-identification, proposal, sign-off and administration is recorded; `audit_log()`, `verify_audit()`.
- **`require cond else "reason"`.** Runtime assertion outside agents; a constraint rule inside them.
- **String interpolation `"Dose: {dose}"`.** Working; PHI taint flows through it.
- **`Map<K, V>`, `while`, `break`, `continue`.** Working.
- **`import "file.pulse"`.** Working: shares declarations across files, with errors shown in the right file.
- **AI-backed agents: `consult(prompt, expect: mg)`.** Working: asks Claude, gets a typed answer with a reason, which still has to pass constraints and sign-off. Prompts cannot contain PHI.
- **Context-aware constraints.** A constraint can see the agent's inputs, e.g. cap fluids at 30 mL/kg of *this* patient's weight.
- **Flagship example: sepsis early warning.** `examples/sepsis/`: NEWS2 + qSOFA scoring, trend alerts, an AI fluid-bolus agent in the safety cage.
- **Multi-specialist review.** `review` blocks, `object "reason"`, `panel(...)`: specialists check each other's proposals; any objection opens a Conflict only a named clinician can `resolve` (`examples/heart_failure/`).
- **Beginner tutorial agent.** `examples/fever/fever.pulse`: a child fever assistant written step by step (class, deidentify, action, agent, constraint, signoff, consult).
- **Friendly errors.** "did you mean" hints for names, fields, units and types; `pulse explain <ErrorKind>`.
