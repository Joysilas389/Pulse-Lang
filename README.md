# Pulse

![tests](https://github.com/Joysilas389/Pulse-Lang/actions/workflows/tests.yml/badge.svg)
![version](https://img.shields.io/badge/version-2.21.0-blue)
![licence](https://img.shields.io/badge/licence-Apache--2.0-green)

**Pulse is a programming language for clinical software and medical AI agents.**

Pulse understands medicine. It knows that a dose is in `mg` and a weight is in `kg`, that a
patient's name is confidential, and that an AI's suggestion needs a safety rule and a
clinician's sign-off. It checks the whole program **before running a single line**, so these
mistakes are caught early:

- **Wrong units**: adding a weight to a volume, or giving `mg` where `mL` was expected.
- **Leaked patient data**: a confidential field sent to the screen, a file, a log, the web or an AI model.
- **Unsafe AI advice**: a proposal with no reason, no safety constraint or no human sign-off.
- **Impossible values**: a child who weighs 500 kg, or an ICD-10 code with a typo.
- **Gaps in clinical tables**: a scoring `match` where a respiratory rate of 11.5 scores
  nothing, or 140 mmHg is both "normal" and "high".
- **Broken promises**: a call that breaks a function's `requires`, and state machines with a
  state nothing can reach or nothing can leave.

```pulse
class Patient {
    confidential name: Text
    weight: kg limit 0.3 kg .. 400 kg
}

agent DosingAgent {
    action propose(p: Deidentified<Patient>) -> mg {
        return p.weight * 15 mg/kg because "15 mg/kg loading dose"
    }
    constraint ceiling(dose: mg) {
        require dose <= 2 g else "exceeds the 2 g single-dose ceiling"
    }
}

let ama = Patient(name: "Ama Mensah", weight: 71 kg)
let p = DosingAgent().propose(ama.deidentify())
signoff(p, by: "Dr. Owusu")
administer(p)          // ADMINISTERED 1065 mg (signed off by Dr. Owusu)
```

> Pulse is a research and teaching language. It is **not** a medical device and is not
> approved for treating patients. Read [CLINICAL_DISCLAIMER.md](CLINICAL_DISCLAIMER.md).

## Installation

Pulse runs on **Windows, macOS, Linux and Android**. It needs **Python 3.10 or newer** and
nothing else. The optional Rust engine makes programs run faster.

Choose your system. The full guide, with troubleshooting, is at
**[docs/get-started/install.md](docs/get-started/install.md)**.

### Windows (Command Prompt or PowerShell)

1. Install Python from [python.org](https://www.python.org/downloads/windows/). On the first
   screen, tick **"Add python.exe to PATH"**.
2. Install [Git for Windows](https://git-scm.com/download/win).
3. Open **Command Prompt** or **PowerShell** and run:

```bat
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
py -m pip install -e .
pulse version
```

### macOS (Terminal)

```sh
xcode-select --install          # provides git; skip if you already have it
brew install python             # or install Python from python.org
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
pulse version
```

### Linux

```sh
sudo apt install python3 git        # Fedora: sudo dnf install python3 git
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
pulse version
```

`install.sh` needs no pip and no internet: it adds the `pulse` and `argon` commands to
`~/.local/bin`. If it says that folder is not on your PATH, run the line it prints.

### Android (Termux)

```sh
pkg install python git
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
pulse version
```

On every system, `pulse version` should print `pulse 2.21.0`. If `pulse` is not found, use
`python -m pulse` instead (on Windows: `py -m pulse`). It works everywhere and does the same
thing.

### Optional: the Rust engine (faster)

With [Rust](https://rustup.rs) installed (on Termux: `pkg install rust`):

```sh
cd engine
cargo build --release
```

Pulse uses it automatically from then on. Loops and number work run about 37 times faster,
and the output is the same. See [docs/ENGINE.md](docs/ENGINE.md).

### Optional: a real AI model

`consult()` asks Claude. Everything else works without it.

```sh
python -m pip install anthropic
```

Then set your key **in the terminal only, never in a program**:

| System | Command |
| :--- | :--- |
| Windows (Command Prompt) | `set ANTHROPIC_API_KEY=your-key` |
| Windows (PowerShell) | `$env:ANTHROPIC_API_KEY="your-key"` |
| macOS, Linux, Termux | `export ANTHROPIC_API_KEY=your-key` |

To practise without a key: `pulse run --mock examples/ai/05_answers.json examples/ai/05_ai_dosing.pulse`.

## Quick start

Save this as `hello.pulse`:

```pulse
let weight = 18.5 kg
let dose = weight * 15 mg/kg
echo "Paracetamol: {dose}"
```

Then run it:

```sh
pulse run hello.pulse
```

```
Paracetamol: 277.5 mg
```

Next steps:

```sh
pulse new my_project              # a project folder with a starter program
pulse check file.pulse            # verify only, run nothing
pulse test file.pulse             # run the test blocks
pulse explain UnitError           # what an error means and how to fix it
argon                             # the Pulse IDE in your browser
pulse argon --install             # add Argon to your desktop / app menu as an app
```

**Try it with nothing installed:** [Argon in your browser](https://joysilas389.github.io/Pulse-Lang/), with the
AI and the coding agent (bring your own key; it stays in your browser).

## Documentation

### 📘 [Download the Pulse Notes book (PDF)](https://joysilas389.github.io/Pulse-Lang/pulse-notes.pdf)

The whole language, Argon (with pictures of the real IDE) and complete medical programs in one
book, with numbered chapters and sections, every example followed by its output. It is rebuilt
from these docs on every change, so the link always gives the newest copy. To make it yourself:
`python tools/build_book.py` (needs Node with Playwright, and `pip install pypdf`).

| | |
| :--- | :--- |
| **[Documentation home](docs/index.md)** | Everything, organised like a reference manual |
| [Installation](docs/get-started/install.md) | Windows, macOS, Linux and Android, step by step |
| [Quick start](docs/get-started/quickstart.md) | Your first programs in ten minutes |
| [Tutorials: the Pulse guide](docs/guide/00-start-here.md) | The whole language from the first line, in 33 chapters, including safety engineering: proven tables, contracts, state machines, traceability, audit trails and device firmware |
| [Use cases](docs/usecases.md) | Complete medical programs written only in Pulse: ePart, a live electronic partograph for the labour ward, a paediatric emergency department, medication safety and an HL7 laboratory results interface, each with requirements, hazards, tests and traceability |
| [Language reference](docs/reference/index.md) | Syntax, types, units, statements, classes, agents, privacy |
| [Built-in function reference](docs/api/index.md) | Every function and method: signature, parameters, returns, errors, example |
| [Command-line reference](docs/cli.md) | Every `pulse` command and option |
| [Libraries](docs/LIBRARIES.md) | 30 installable clinical libraries: renal, dosing, growth, trials, genomics ... |
| [Running in production](docs/PRODUCTION.md) | Workers, HTTPS, health and metrics, logs, the audit trail, Docker and speed |
| [Changelog](docs/changelog.md) | What each version added |

## What Pulse has

- **Units of measure** checked at compile time, with conversion (`0.5 g + 250 mg`), clinical types (`type SystolicBP = mmHg`) and UCUM spellings (`250 ug`, `37.2 Cel`).
- **Identifier types** that never mix: `type PatientId = Text;` and `type DrugCode = Text;`.
- **Patient privacy** by taint tracking: `confidential` fields, `deidentify()`, `pseudonymize()`, `redact()`.
- **AI agents in a safety cage**: reasoning traces, constraints, specialist review, human sign-off, consent checks, declared tools (`uses`), model timeouts and a refuse-or-escalate state machine.
- **A tamper-evident audit trail**: every run or server call chained with SHA-256 (or HMAC with `PULSE_AUDIT_KEY`), recording who, what, the outcome, and the Pulse version and program hash. `pulse audit` lists each function's effects.
- **Hospital servers**: `api` functions with roles, contracts and structured error codes (422, 401, 403), served with `pulse serve`: isolated workers, HTTPS, `/health`, `/metrics`, JSON logs, an audit trail and a Dockerfile.
- **Device firmware**: `pulse build --target c` writes `.h` and `.c` C99 with no heap, fixed-width numbers, range checks, a latched safe state and a watchdog. The machine logic it translates (states, guards, field assignments, limits, faults, watchdog) behaves exactly like the Python and Rust engines; `on enter` actions become hooks your device code fills in.
- **Clinical data**: CSV, JSON, FHIR R4, HL7 v2, ICD-10, ICD-11, LOINC and SNOMED CT codes, clinical text tools.
- **Saved records** in SQLite or PostgreSQL, with optional encryption.
- **Hospital workflows**: departments, referrals, handovers, events and alerts.
- **Tools**: a formatter, a REPL, a test runner, a debugger, an IDE (Argon) with an AI coding agent for any model (`docs/AGENT.md`), go to definition, rename, quick fixes and Git, a language server and VS Code extension (`docs/EDITORS.md`), and a web service mode for PHP and Java.
- **Three ways to run**: a Python interpreter, a Rust virtual machine, and compiled C for devices, all giving the same results.
- **Familiar syntax**: Pulse style, Java style and PHP style can be mixed.

## Running the tests

```sh
python -m unittest discover -s tests       # the test suite
python tools/guide_check.py                # every documentation example
python tools/engine_check.py               # both engines agree (needs the Rust engine)
python tools/bug_hunt.py 20000             # alter the examples 20000 ways each and look for bugs
```

## Project layout

```
pulse/          the language: lexer, parser, checker, Python interpreter, CLI
engine/         the Rust engine
registry/       the clinical libraries
examples/       example programs
docs/           documentation
tests/          tests
tools/          documentation and engine checks
```

## Licence

Pulse is open source under the [Apache License 2.0](LICENSE). Security issues: see
[SECURITY.md](SECURITY.md).
