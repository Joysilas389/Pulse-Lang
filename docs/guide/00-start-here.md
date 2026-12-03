# 0. Start here

Welcome to the Pulse guide. It teaches Pulse from the very first line, one small step at a
time. You don't need to have programmed before, but if you know PHP or Java you will find
many familiar spellings.

## What Pulse is

Pulse is a **specialised programming language for medicine**. You use it to write programs
that work with patients, doses, vital signs, lab results, clinical notes, hospital records
and AI assistants.

General languages such as Python, Java or PHP describe everything in everyday computing
words: strings, floats, objects. Pulse speaks the language of the people who use it:
clinicians, clinical informaticians and bioinformaticians. A weight is in `kg`, a dose is
in `mg`, a diagnosis is an `ICD10` code, a patient's name is `confidential`, and an AI
helper is an `agent` that needs a nurse's sign-off. Because Pulse understands these words,
it can check them for you.

Most languages let you make dangerous mistakes and only find out when the program is
running, or never. Pulse checks your whole program **before it runs a single line**. If it
finds a problem, it tells you where and why, and runs nothing. It catches problems such as:

- **Wrong units.** Adding a weight to a volume, or giving `mg` where `mL` was expected.
- **Leaking patient data.** Printing a patient's name, or sending it to an AI model, a file
  or a web address.
- **Unsafe AI advice.** An AI suggestion that has no reason, or is not checked by a safety
  rule and approved by a person.
- **Impossible values.** A child who weighs 500 kg, or a mistyped ICD-10 code.

Pulse is a teaching and research language. It is **not** approved for treating real
patients. Every example in this guide is for learning only.

## Install it

Pulse needs **Python 3.10 or newer** and **Git**. It runs on Windows, macOS, Linux and
Android phones (with Termux). Open a terminal (on Windows: **Command Prompt** or
**PowerShell**; on a Mac: **Terminal**), then follow the steps for your computer.

**Windows** (install Python from [python.org](https://www.python.org/downloads/) with
"Add python.exe to PATH" ticked, and [Git for Windows](https://git-scm.com/download/win)):

```sh
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
py -m pip install -e .
```

**macOS** (Python from [python.org](https://www.python.org/downloads/) or Homebrew):

```sh
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
```

**Linux** (first `sudo apt install python3 git` on Debian or Ubuntu, or
`sudo dnf install python3 git` on Fedora), then the same three lines as macOS.

**Android**: install [Termux](https://termux.dev), then:

```sh
pkg install python git
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh
```

This adds two commands: `pulse` (the language) and `argon` (the Pulse IDE). Check that it
worked:

```sh
pulse version
```

If your terminal says `pulse` is not found, `python -m pulse version` (Windows:
`py -m pulse version`) always works from the `Pulse-Lang` folder. The
[installation guide](../get-started/install.md) has every detail: the optional Rust engine,
the AI key, PostgreSQL and fixes for common problems.

To get a newer version later, go to the `Pulse-Lang` folder and pull the changes, then repeat
the install line for your system:

```sh
git pull
```

## Run your first program

Make a file called `hello.pulse` with this line in it:

```pulse
echo "Ward round starting";
```

Then run it:

```sh
pulse run hello.pulse
```

You see:

```output
Ward round starting
```

That's a complete Pulse program.

## Or use Argon, the Pulse IDE

Argon is an editor made for Pulse. It shows your code, a live simulator, a terminal and
this guide side by side. Start it in the folder where your programs live:

```sh
cd Pulse-Lang
argon
```

It prints an address such as `http://127.0.0.1:7700/#token=...`. Open that address in your
phone's or computer's browser. Chapter 22 explains every part of Argon.

## The commands you will use most

| Command | What it does |
| :--- | :--- |
| `pulse run file.pulse` | checks the program, then runs it (on the fast Rust engine once it is built, see `docs/ENGINE.md`) |
| `pulse check file.pulse` | only checks it (runs nothing) |
| `pulse test file.pulse` | runs the `test` blocks in the file (chapter 19) |
| `pulse fmt file.pulse` | tidies the layout: indentation, spaces, blank lines (never changes what the code means) |
| `pulse repl` | try Pulse one line at a time; every line gets the same checks as a whole program |
| `pulse explain PHILeak` | explains an error and how to fix it |
| `pulse audit file.pulse` | a compliance report: confidential fields, `declassify` releases, agents, library hashes |
| `pulse new myproject` | starts a new project folder with a sample program |
| `argon` | opens the Pulse IDE |

## How to read this guide

Each chapter builds on the ones before it, so read them in order the first time. Every
grey box marked `pulse` is a complete program: copy it into a file and run it. The box
after it shows exactly what it prints. These outputs are not typed by hand. Every example
is run automatically each time Pulse changes, so the guide always matches the language.

When a box shows an error, that's on purpose: it shows what Pulse says when something is
wrong. In error messages the file is called `example.pulse`; you will see your own file
name instead.

| Chapter | You learn |
| :--- | :--- |
| [1. Your first program](01-first-program.md) | printing, comments, how Pulse reads a file |
| [2. Variables and constants](02-variables.md) | storing values and giving them names |
| [3. Numbers and units](03-numbers-and-units.md) | doses, weights and rates that can't be mixed up |
| [4. Text](04-text.md) | words, sentences and patterns |
| [5. Making decisions](05-decisions.md) | `if`, `switch`, true and false |
| [6. Loops](06-loops.md) | doing something many times |
| [7. Functions](07-functions.md) | naming a piece of work so you can reuse it |
| [8. Lists, maps, sets and queues](08-collections.md) | many values at once |
| [9. Classes and objects](09-classes.md) | your own record types, such as `Patient` |
| [10. Errors](10-errors.md) | reading error messages, `try` and `catch` |
| [11. Patient privacy](11-privacy.md) | `confidential` data and how Pulse protects it |
| [12. Dates and clinical codes](12-dates-and-codes.md) | ages, follow-up dates, ICD-10, LOINC, SNOMED |
| [13. Files and data](13-files-and-data.md) | text files, JSON, CSV, HL7 and FHIR |
| [14. Medical language](14-medical-language.md) | reading clinical notes |
| [15. Agents and AI](15-agents-and-ai.md) | safe AI advice with rules and sign-off |
| [16. Asking people](16-asking-people.md) | forms, choices and approvals |
| [17. Saved records](17-records.md) | keeping patients between runs, encryption |
| [18. Departments and events](18-departments-and-events.md) | referrals, handovers and alerts |
| [19. Testing and documentation](19-testing.md) | proving your program works |
| [20. Modules and libraries](20-libraries.md) | sharing code between files and people |
| [21. The web and other languages](21-web.md) | PHP, Java and web services |
| [22. Argon, the Pulse IDE](22-argon.md) | the editor, simulator and terminal |
| [23. Error reference](23-error-reference.md) | every error, what it means, how to fix it |
| [24. Cheat sheet](24-cheat-sheet.md) | everything on one page |

Chapters 25 to 31 are for engineering software that must not fail: the tools Pulse gives
for the hard problems of safety-critical code.

| Chapter | You learn |
| :--- | :--- |
| [25. Matching values](25-match.md) | `match`, and scoring tables Pulse proves have no gaps or overlaps |
| [26. Contracts](26-contracts.md) | `requires`, `ensures` and `invariant`: promises checked on every call |
| [27. State machines](27-state-machines.md) | devices and workflows whose every move is checked and audited |
| [28. Your own units](28-custom-units.md) | drops, tablets, kcal and mEq, checked like built-in units |
| [29. Reliable code](29-reliability.md) | `retry` with backoff for unreliable services, and `\|>` pipelines |
| [30. Putting it together](30-worked-example.md) | an early-warning system using all of them, with tests |
| [31. Requirements and hazards](31-requirements.md) | `requirement`, `hazard`, `satisfies`, `verifies` and `pulse trace`: evidence for regulators |
| [32. Safety from the server to the device](32-server-to-device.md) | identifier types, declared AI tools, the audit trail and effects, safe states and watchdogs built into C |
