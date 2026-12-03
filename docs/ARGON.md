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

### Or open it in your browser

**[Argon in your browser](https://joysilas389.github.io/Pulse-Lang/)** needs nothing installed: the real Pulse runs inside the
page, and your files stay in that browser. It has the same buttons: the AI and the coding
agent work with your own key (kept in that browser, sent only to the model service), the
terminal is a Pulse console, and Preview calls api functions. Git and the step debugger need
Argon on your computer. See
[Argon in your browser](get-started/install.md#argon-in-your-browser).

### Or install it as an app

```sh
pulse argon --install
```

adds an **Argon** icon to the desktop and Start menu (Windows), Applications (macOS), the
app menu (Linux) or the Termux:Widget list (Android). The icon opens Argon in its own window
on your **Pulse Projects** folder, reuses it if it is already open, and stops it five minutes
after you close the window. `pulse argon --uninstall` removes the icons. See
[Argon as an app](get-started/install.md#argon-as-an-app).

## The screen

| Area | What it does |
| :--- | :--- |
| **Files** (left) | The project folder: open, create (+ File, + Folder), rename and delete files. |
| **Outline** (left) | Classes (confidential fields in red), functions, agents, enums and protocols in the open file. Tap to jump. |
| **Libraries** (left) | Install or remove Pulse libraries with one tap. |
| **Docs** (left) | This guide, the language specification, the topic guide and installed libraries' READMEs. |
| **Git** (left) | Your changes, commit, push and pull. See [Git](#git). |
| **Editor** (middle) | Tabs, Pulse colours, line numbers, red underlines on errors (hover the red dot for the message). |
| **Agent** (right) | The [coding agent](AGENT.md): it writes and tests Pulse for you; you accept or reject each changed file. |
| **Simulator** (right) | Runs the program as you type and shows Output, Variables, Alerts, Doses, Files and the Audit log. |
| **Run** (bottom) | Only your program's output, then "Process finished with exit code 0". When a program asks a question (`form()`, `confirm()`), type the answer in the line at the bottom. **Stop** and **Rerun** buttons. |
| **Terminal** (bottom) | A clean shell in the project folder for commands like `pulse libs`. It does not read your personal startup files (`~/.bashrc`, `~/.profile`), so servers or banners they start stay out of Argon. |
| **Problems** (bottom) | Every error and warning; tap one to jump to it. Many have a **Fix** button. |
| **Debug** (bottom) | The [debugger](#debugger): call stack, variables, output and a box to check values. |
| **Uses** (bottom) | Every place a name is used, after **Find uses**. |

On a phone the areas become pages: use **Files, Code, Simulator, Terminal** at the bottom. A
row of symbol keys (Tab, `{ } ( ) ; " = < > . -> [ ] $`) sits above the keyboard. Its first
key, **...**, opens the code actions menu (go to definition, find uses, rename, quick fix,
breakpoint), so everything below works on a phone without the keyboard shortcuts.

Buttons: **Run** (runs the file in the Run window; `form()` and `confirm()` questions are
answered there), **Debug** (runs it in the [debugger](#debugger)), **Test** (runs its `test` blocks), **Safety doc** (the clinical safety summary from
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

## Coding agent

The **Agent** tab (next to **Simulator**) is an AI agent that writes Pulse for you, with Claude
or any other model service. It plans, writes, checks every change with Pulse, tests and
simulates, then shows you each file to accept or reject. It can also write libraries and
install, uninstall, publish or retire them, asking you first. Set your model's key in the
terminal before starting Argon. Each agent shows what it has spent and stops at the
spending limit you set. Several agents can work at once, each in its own copy of the
project; the **Agents** button opens the Agent Manager, which lists everything waiting for
you. See [the coding agent](AGENT.md).

## AI in the editor

Argon has AI inside the editor, as well as the agents:

- **Ask AI (Ctrl+K, or the ✦ AI button).** Select some code, or just put the cursor where new
  code should go, and say what to change ("add a check that the weight is between 2 kg and
  150 kg"). The model writes the new code; Pulse checks the whole file with the change
  *before you see it*, and if the change brought new errors the model is asked once more to
  fix them. You see the diff and Pulse's verdict, then press **Accept** or **Reject**. Nothing
  is saved until you save, and Ctrl+Z undoes an accepted change.
- **Suggestions as you type.** Switch them on under *Model and suggestions* in the Ask AI
  window. After a short pause at the end of a line, the model proposes the next few lines in
  grey. **Tab** takes them (on a phone, tap **✦ Accept suggestion** at the bottom); any other
  key, or Esc, ignores them. They are off until you switch them on, because each suggestion
  is a small paid call. With Claude they use `claude-haiku-5-5`, which is fast and cheap,
  unless you name another model.

Both use the model service you choose in the Ask AI window, with the key you set in the
terminal (see [the coding agent](AGENT.md#set-it-up)). The window shows what the editor's AI
has cost this session.

## Preview a web app

**Preview** (in the toolbar, or the Preview tab on the right) runs the open file as a real
web app on this device and shows it beside the code:

- **Web page**, for programs that ask with `form`, `choose`, `pick` or `confirm`: the page
  `pulse app` serves, which you can fill in right there. **Open** shows it in its own
  browser tab.
- **API functions**, for programs with `api function`s: the page `pulse serve` shows a
  browser, with a card per function, a box per input and a **Call** button that shows the
  JSON reply. Functions that need a role ask for a staff name and PIN. If a `staff.csv`
  sits next to the file, the preview uses it.

Both are Bootstrap 5 pages, the same ones your users will see.

Argon picks the right kind from the code. After an edit, save and press **Restart**. The
preview listens on this device only and stops when you press **Stop** or close Argon. Unlike
the simulator it is the real program: files and records it saves are real, and `consult`
uses your key.

## Find your way around the code

- **Go to definition** (F12, Ctrl+B, or Ctrl+click a name): jumps to where a variable,
  function, class, field, action, enum value or parameter is declared, even in another file
  or an installed library.
- **Find uses** (Shift+F12): lists every place the name is used in the **Uses** window, and
  highlights them in the editor (the declaration in green). Tap a line to go there.
- **Rename** (F2): renames a name everywhere it is used, in every file of the project. It only
  renames what really is the same thing: another variable called `weight` in a different
  function is left alone. Argon compiles the result first and refuses a rename that would break
  the program (for example a name that is already taken). Files that are not open are saved
  for you.
- **Go back** (Alt+Left): returns to where you were before the last jump.

## The coding friend

Every error in the Problems window has a **💡 Explain** button. It opens the coding friend,
which says, in plain words:

- **What happened** on that line;
- **Why Pulse stops this**, usually the patient-safety reason;
- **What Pulse expects**, with a wrong and a right example;
- **Fix it for me**: when the fix is certain, one tap applies it (you see the line before
  and after first). Ctrl+Z undoes it.

When a Run or Test stops on an error, a **💡 Explain this error and fix it** button appears
under the output, and the simulator offers the same. On a phone, tap the
"1 error(s)" note in the status bar. F1 opens the friend for the first error.

The friend needs no AI and no internet, so it works the same in the browser. On a computer
with an AI key set in the terminal, **✦ Ask the AI to fix it** hands the error to the AI
in the editor, which shows its change for you to accept. `pulse explain FILE` does the same
in the terminal.

## Quick fixes

Many Pulse errors know their own fix. Those problems get a **Fix** button in the Problems
window, and Ctrl+. (or **...** then **Quick fix**) offers the fixes for the line you are on.
For example:

| Problem | Fix |
| :--- | :--- |
| `unknown unit 'degc'` | change it to `degC` |
| a misspelt name or action, such as `c.descrbe()` | change it to `describe` |
| patient data printed | wrap it in `pseudonymize(...)` |
| a record passed to an agent | change the parameter to `Deidentified<Child>`, or the argument to `.deidentify()` |
| a constraint without a reason | add `because "TODO: the reason"` |
| a switch that misses enum values | add the missing `case` lines |
| a LOINC or SNOMED code with a wrong check digit | use the right check digit |
| an ICD-10 code in an `ICD11` variable (or the other way round) | swap the type |

Ctrl+Z undoes a fix.

## Debugger

The debugger pauses your program at the lines you choose so you can see every variable.

1. Tap a line number to put a red dot (a **breakpoint**) on it. Tap again to remove it. F9 does
   the same for the line the cursor is on.
2. Press **Debug** at the top (or F5). Argon saves your files and runs the program. It pauses
   at the first breakpoint it reaches, highlights that line in yellow and opens the **Debug**
   window.
3. Look at the **Variables** (tap one to print it in Output) and the **Call stack** (tap a
   line to see where it was called from). Type an expression such as `weight * 2` in the
   **value of** box and press Enter.
4. Go on with **Continue** (F5), **Next** (F10, the next line), **Into** (F11, into a function
   called on this line) or **Out** (Shift+F11, finish this function). **Stop** (Shift+F5) ends
   it. While the program runs, **Pause** stops it wherever it is.

You can add or remove breakpoints while debugging. When the program asks a question
(`form()`, `choose()`, `pick()`, `confirm()`), a small box pops up for the answer. Confidential
values stay hidden: they show as `<confidential>` or `<redacted>`. Breakpoints are remembered
when you close Argon. See [the debugger](DEBUGGER.md) for more.

## Git

The **Git** panel on the left saves versions of your project with Git and sends them to GitHub
or another server. Git must be installed (on Termux: `pkg install git`).

- If the folder isn't a Git repository yet, press **Start a repository**.
- **Changes** lists files you changed (M), added (N or A) or deleted (D). Tap a file to see
  exactly what changed, in green and red. **+** stages a file (puts it in the next commit);
  **−** takes it out again. **+ all** and **− all** do every file.
- Type a message saying what you changed and press **Commit** (Ctrl+Enter). If nothing is
  staged, **Commit all** commits every change.
- **Push** sends your commits to the remote (the first push also creates the branch there);
  **Pull** brings in new commits and reloads open files. The panel title shows the branch and
  how many commits are waiting to be pushed (↑) or pulled (↓).
- **Recent commits** lists the last commits.

Before your first commit, tell Git who you are, once, in the Terminal:

```sh
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Argon never asks for passwords. To push to GitHub, set up your login once in the Terminal (a
credential helper with a personal access token, or an SSH key) and push there once; after
that **Push** works from the panel. If a push needs a login that isn't set up, Argon says so
instead of waiting.

## Keys

| Keys | Action |
| :--- | :--- |
| Ctrl+S | save |
| Ctrl+Enter | run |
| Ctrl+Space | suggestions (they also appear as you type) |
| Ctrl+/ | comment or uncomment lines |
| Ctrl+F | find and replace |
| Tab / Shift+Tab | indent / unindent (works on several lines) |
| F12, Ctrl+B or Ctrl+click | go to definition |
| Shift+F12 | find uses |
| F2 | rename |
| Ctrl+. | quick fix |
| F1 | coding friend: explain the first error and fix it |
| Alt+Left | go back |
| F9 | add or remove a breakpoint |
| F5 | debug, or continue when paused |
| F10 / F11 / Shift+F11 | next line / step into / step out |
| Shift+F5 | stop debugging |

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
- Files can only be opened and saved inside the project folder, and Git only stages files
  inside it.

## Other editors

Prefer VS Code, Neovim, Helix or Emacs? The same checks, quick fixes, navigation and debugger
work there too: see [Pulse in other editors](EDITORS.md).
