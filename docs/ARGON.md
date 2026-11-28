# Argon: the Pulse IDE

Argon is where you write, check, simulate and run Pulse programs. It runs on your own
device (phone with Termux, or a computer) and opens in the browser. It needs no internet
and nothing extra to install.

## Start it

```sh
cd ~/Pulse-Lang && sh install.sh     # once, after git pull (adds the argon command)
cd ~/my-clinic                       # your project folder (pulse new my-clinic makes one)
argon
```

Argon prints an address like `http://127.0.0.1:7700/#token=...`. On Termux it tries to open it
for you; otherwise copy it into your phone's browser. Keep the Termux window open while you
work; press Ctrl+C there to stop Argon. `argon some/folder` opens another folder, and
`--port 7800` picks another port.

## The screen

| Area | What it does |
| :--- | :--- |
| **Files** (left) | The project folder: open, create (+ File, + Folder), rename and delete files. |
| **Outline** (left) | Classes (confidential fields in red), functions, agents, enums and protocols in the open file. Tap to jump. |
| **Libraries** (left) | Install or remove Pulse libraries with one tap. |
| **Docs** (left) | This guide, the language specification, the topic guide and installed libraries' READMEs. |
| **Editor** (middle) | Tabs, Pulse colours, line numbers, red underlines on errors (hover the red dot for the message). |
| **Simulator** (right) | Runs the program as you type and shows Output, Variables, Alerts, Doses, Files and the Audit log. |
| **Run** (bottom) | Only your program's output, then "Process finished with exit code 0". When a program asks a question (`form()`, `confirm()`), type the answer in the line at the bottom. **Stop** and **Rerun** buttons. |
| **Terminal** (bottom) | A clean shell in the project folder for commands like `pulse libs`. It does not read your personal startup files (`~/.bashrc`, `~/.profile`), so servers or banners they start stay out of Argon. |
| **Problems** (bottom) | Every error and warning; tap one to jump to it. |

On a phone the areas become pages: use **Files, Code, Simulator, Terminal** at the bottom. A
row of symbol keys (Tab, `{ } ( ) ; " = < > . -> [ ] $`) sits above the keyboard.

Buttons: **Run** (runs the file in the Run window; `form()` and `confirm()` questions are
answered there), **Test** (runs its `test` blocks), **Safety doc** (the clinical safety summary from
`pulse doc`), **Save**. Files also save themselves a few seconds after you stop typing.

The Run and Terminal windows each have a **Copy** button. It copies everything in the window, or
only the part you selected if you highlighted some text first.

## Dot completion

Typing a dot drops down what can follow it, with types: a class's fields and actions after
`child.`, Text and list actions after `note.` or `kids.`, `year/month/day` after a date,
`code/system/display` after a code, an enum's values after `Triage.`, and everything a
library offers after `fluids.` (accepting adds `import fluids;` if needed). It uses the
types the checker worked out, so chains like `kids.first().born.` work too.

## What is this word?

Click or move the cursor onto a word and the bar under the editor says what it is: a
variable's type and units (`d: mg [mass]`), a function's parameters, a class's fields, or a
unit. If the value holds confidential patient data, the bar turns amber and says so: it
cannot be printed, saved to a file or sent without `declassify()`. This works on phones too,
where there is no mouse to hover with.

## Keys

| Keys | Action |
| :--- | :--- |
| Ctrl+S | save |
| Ctrl+Enter | run |
| Ctrl+Space | suggestions (they also appear as you type) |
| Ctrl+/ | comment or uncomment lines |
| Ctrl+F | find and replace |
| Tab / Shift+Tab | indent / unindent (works on several lines) |

## The simulator is safe

The simulator runs your program for real, but nothing real is touched:

- files the program writes go to a throwaway folder (shown under **Files**, marked "not really written");
- `records(...)` uses a throwaway copy of the database (PostgreSQL: an empty temporary one);
- web services (`http_get`, `http_post`) are not called;
- the AI model is not asked, unless an `answers.json` (or `<file>_answers.json`) sits next to
  the file, in which case its scripted answers are used;
- `form()`, `confirm()`, `choose()` and `pick()` stop the simulation with a note: press **Run**;
- a run is stopped after 8 seconds (a loop that never ends);
- values of variables that hold confidential data are shown as *confidential (hidden)*, and
  records show their confidential fields as `<redacted>`.

Turn **Live** off at the top to stop simulating as you type.

## Security

- Argon listens on this device only (127.0.0.1): other phones or computers on the Wi-Fi can't
  reach it.
- Every request needs the secret token from the address, so other web pages you visit can't use
  your files or terminal. Don't share the address.
- Files can only be opened and saved inside the project folder.
