# 22. Argon, the Pulse IDE

An **IDE** (integrated development environment) puts everything you need to program in
one window: an editor, a way to run your program, a terminal and documentation. Argon is
the IDE made for Pulse. It runs on your own phone or computer, opens in your browser, and
needs no internet.

## Starting and stopping

```sh
cd ~/Pulse-Lang && git pull && sh install.sh     # once, after each update
cd ~/my-clinic                                   # your project (pulse new my-clinic makes one)
argon
```

Argon prints an address such as `http://127.0.0.1:7700/#token=...`. On Termux it tries
to open your browser; otherwise copy the address into it. Keep the terminal window open
while you work.

- To **stop** Argon, press Ctrl+C in that terminal window.
- To **start it again**, type `argon` again in the same folder. It prints a new address
  each time.
- `argon some/folder` opens another folder; `argon --port 7800` uses another port.

## The screen

```
+-------------+---------------------------+----------------+
| Files       |  main.pulse  fever.pulse  |  Simulator     |
| Outline     |                           |  Output        |
| Libraries   |  1  class Child {         |  Variables     |
| Docs        |  2      confidential ...  |  Alerts, Doses |
|             |                           |  Files, Audit  |
+-------------+---------------------------+----------------+
| Run | Terminal | Problems                                |
+----------------------------------------------------------+
```

| Area | What it's for |
| :--- | :--- |
| **Files** | your project's files: open, create, rename and delete them |
| **Outline** | the classes, functions, agents and enums in the open file; tap one to jump to it. Confidential fields are red |
| **Libraries** | install and remove libraries with one tap (chapter 20) |
| **Docs** | this guide, chapter by chapter, plus the language specification and each installed library's README |
| **Editor** | your code, with colours, line numbers and red underlines where there are errors |
| **Simulator** | runs your program as you type and shows what it would do |
| **Run** | runs the program for real and shows only its output |
| **Terminal** | a command line in the project folder, for commands such as `pulse libs` |
| **Problems** | every error and warning; tap one to jump to its line |

On a phone, the areas become pages: switch between **Files, Code, Simulator and
Terminal** with the buttons at the bottom. A row of symbol keys (Tab, `{ } ( ) ; " = < >`
and more) sits above the keyboard, because those are awkward to type on a phone.

## Writing code

- Errors appear **as you type**, underlined in red. Hover over or tap the red dot in the
  margin to read the message. The same messages are listed under **Problems**.
- **Suggestions** appear as you type: names from your program, Pulse's built-ins, units
  and installed libraries. Press Enter or Tab to accept one.
- **Type a dot** to see what can follow it, with each item's type:
  - after a variable such as `child.`: the fields and actions of its class
    (`weight  kg`, `dose()  → mg`). Confidential fields are marked, and after
    `deidentify()` they are left out;
  - after Text, a list, a map, a date, a code or a dose: their actions and parts
    (`note.upper()`, `kids.first()`, `born.year`, `dx.display`, `dose.to(...)`);
  - after an enum name such as `Triage.`: its values;
  - after a library name such as `fluids.`: everything the library offers. Choosing one
    writes just the function's name, since library functions are used without a prefix,
    and adds `import fluids;` at the top if it isn't there yet.
- Brackets and quotes close themselves.
- Files save themselves a few seconds after you stop typing (or press Ctrl+S).

| Keys | Action |
| :--- | :--- |
| Ctrl+S | save |
| Ctrl+Enter | run |
| Ctrl+Space | show suggestions |
| Ctrl+/ | comment or uncomment the selected lines |
| Ctrl+F | find and replace |
| Tab / Shift+Tab | indent / unindent |
| Ctrl+K | Ask AI to change the selected code |

**AI in the editor.** Select some code and press Ctrl+K (or **✦ AI**), then say what to
change. Pulse checks the result before you see it, and you accept or reject the diff. You
can also switch on AI suggestions as you type: grey text that Tab accepts. Both need a
model key set in the terminal, and each call costs a little; Argon shows how much.

**Preview** runs a program that asks with `form` or has `api function`s as a real web page
or API beside the code, so you can try it as your users will.

## The simulator: see changes as you code

The simulator runs your program every time you pause typing and shows the result beside
the code: **Output**, **Variables** (their values at the end), **Alerts**, **Doses** given,
**Files** written, and the **Audit** log.

It is completely safe, because nothing real is touched:

- files the program writes go to a throwaway folder;
- saved records use a throwaway copy of the database;
- web services are not called;
- the AI model is not asked. If an `answers.json` file sits next to your program, its
  answers are used instead (chapter 15), so you can simulate agents for free;
- questions to a person (`form`, `confirm`, `choose`, `pick`) pause the simulation: press
  **Run** to answer them;
- a run that takes more than 8 seconds is stopped;
- confidential values are shown as *confidential (hidden)*.

Turn **Live** off at the top to stop simulating as you type.

## Run, Test and Safety doc

- **Run** runs the open file for real, as `pulse run` does, in the **Run** window at the
  bottom. You see only your program's output, then `Process finished with exit code 0`
  (or the error). When the program asks a question, type the answer in the line at the
  bottom of the Run window. **Stop** ends a running program; **Rerun** runs it again.
- **Test** runs the file's `test` blocks (chapter 19).
- **Safety doc** shows the clinical safety summary from `pulse doc`.

**Copy**, in the Run and Terminal windows, copies everything in the window, or just the
part you selected first. Paste it into a message or a document.

`consult` calls in a Run use real Claude credit when `ANTHROPIC_API_KEY` is set in the
terminal where you started Argon.

## When something is wrong: the coding friend

Every error has a **💡 Explain** button (in the Problems window, under a Run that failed,
and in the simulator; on a phone, tap the "1 error(s)" note at the bottom). It explains the
error in plain words: what happened, why Pulse stops it, and what Pulse expects, with an
example. When the fix is certain, **Fix it for me** applies it. Try it:

```pulse
var dose = 500 mg;
if (dose > 4000) {
    echo "too much";
}
```

```output
example.pulse:2:10: error [UnitError] cannot compare mg [mass] and Number
      2 | if (dose > 4000) {
        |          ^
        = hint: a bare number has no unit; write e.g. '4000 mg' instead of '4000'

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

The friend says a bare number has no unit, explains that comparing a dose to a plain number
is how tenfold errors happen, and offers **Write 4000 mg**.

In the terminal, `pulse explain FILE` gives the same help, and `pulse explain FILE --fix`
applies the certain fixes.

## The terminal

The **Terminal** tab is a command line in your project folder, like the terminal in
IntelliJ IDEA or on a Mac. Type a command and press Enter:

```sh
pulse libs
pulse install fluids
pulse test main.pulse
ls
```

Ctrl+C stops a running command. The up and down arrows bring back earlier commands. It
starts clean, without your personal startup files (`~/.bashrc` and `~/.profile`), so
nothing they print or start appears in Argon.

## Security

- Argon listens only on your device (127.0.0.1). Other phones and computers on the same
  Wi-Fi can't reach it.
- Every request needs the secret token in the address, so other web pages can't use your
  files or terminal. Don't share the address.
- Argon only opens and saves files inside the project folder.

Next: [23. Error reference](23-error-reference.md)
