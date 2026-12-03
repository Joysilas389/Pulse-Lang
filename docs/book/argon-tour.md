# Argon: a guided tour

Argon is the Pulse IDE: an editor, a live simulator, a runner, a test runner, a debugger, Git
and a coding friend that explains errors, all in one window. This chapter walks through it
with pictures of the real Argon. The next chapter is the full manual.

## Three ways to open Argon

| How | Command or link | Good for |
| :--- | :--- | :--- |
| In the browser | joysilas389.github.io/Pulse-Lang | trying Pulse on any phone or computer, nothing to install |
| From a terminal | `argon` (or `pulse argon`) in a project folder | Termux on Android, or any computer |
| As an app | `pulse argon --install` once, then the **Argon** icon | everyday work on Windows, macOS, Linux and Android |

The browser version runs the real Pulse inside the page and keeps your files in that
browser. It has the same buttons: the AI and the coding agent work with your own key (kept
in that browser), the terminal is a Pulse console, and Preview calls api functions. Git and
the step debugger need Argon on your own device.

```sh
pulse new my-clinic        # a new project folder with an example
cd my-clinic
argon                      # prints an address; it opens in your browser
```

## The screen

![Argon on a computer: files on the left, the editor in the middle, the live simulator on the right and the Run window at the bottom](shot:editor)

- **Left:** the project's files, the outline of the open file, libraries, documentation and Git.
- **Middle:** the editor, with Pulse colours, line numbers and a red underline on any error.
- **Right:** the simulator, which runs your program safely every time you stop typing.
- **Bottom:** Run, Problems, the debugger, the terminal and Uses.
- **Top:** Live (simulate as you type), Save, ▶ Run, Debug, Test, Safety doc, AI, Preview and Agents.

## Writing code

Type, and Argon checks the file as you go. Errors are underlined in red, and the status bar
at the bottom says how many there are. Suggestions appear as you type, and after a dot they
list a record's fields and actions, with confidential fields marked.

```pulse
class Child {
    confidential String name;
    kg weight limit 0.5 kg .. 150 kg;
}

function mg paracetamol(kg weight) requires weight >= 3 kg else "weigh the child" {
    return min(weight * 15 mg/kg, 1000 mg);
}

var ama = new Child(name: "Ama", weight: 16 kg);
echo "Dose: " + paracetamol(ama.weight);
```

```output
Dose: 240 mg
```

## The live simulator

With **Live** ticked, every pause in typing runs the program in a safe sandbox: files it
writes go to a throwaway folder, no AI is called and nobody is asked anything. The tabs show
what happened.

![The simulator's Variables tab: values of top-level variables, with confidential ones hidden](shot:simulator)

| Tab | Shows |
| :--- | :--- |
| Output | what the program printed, and where it stopped if it failed |
| Variables | each top-level variable (confidential values are hidden) |
| Alerts | alerts the program raised |
| Doses | every dose given, with who gave it |
| Files | files the program would have written |
| Audit | the tamper-evident audit log |

## Run and Test

**▶ Run** runs the open file for real, as `pulse run` does, and shows only the program's
output in the Run window, then the exit code. **Test** runs the file's `test` blocks.

![The Run window after pressing Run](shot:run)

![The Run window after pressing Test: every test with PASS or FAIL](shot:test)

## When something is wrong: the coding friend

Every error has a **💡 Explain** button (in Problems, under a failed Run, in the simulator,
and on the "1 error(s)" note in the status bar). It says what happened in plain words, why
Pulse stops it, and what Pulse expects, with a wrong and a right example. When the fix is
certain, **Fix it for me** applies it in one tap.

![The coding friend explaining a bare number compared with a dose, and offering the fix](shot:friend)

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

Here the friend offers **Write 4000 mg**. In a terminal, `pulse explain FILE` gives the
same help and `pulse explain FILE --fix` applies the certain fixes.

## Problems and quick fixes

The **Problems** window lists every error and warning. Tap one to jump to it. Many have a
**Fix** button, and Ctrl+. (or the **...** key on a phone) shows the fixes for the line you
are on.

![The Problems window with an error, its Explain button and a quick fix](shot:problems)

## The safety document

**Safety doc** writes a clinical safety summary of the open file: confidential fields,
limits, contracts, AI constraints, requirements and hazards. It is the same as `pulse doc`.

![The safety summary for a dosing program](shot:safety)

## Finding your way around

- **Go to definition** (F12, or Ctrl+click) jumps to where a name is declared.
- **Find uses** (Shift+F12) lists every place a name is used, in the Uses window.
- **Rename** (F2) renames a variable, field or function everywhere it is used.
- **Outline** (left) lists the classes, functions, agents and enums in the file.

![The Outline panel: classes with their fields (confidential fields marked), and functions](shot:outline)

## The debugger

Tap a line number to add a breakpoint (or press F9), then **Debug** (F5). The program stops
there; the Debug window shows the call stack and variables, and a box where you can check a
value. Next (F10), Into (F11) and Out (Shift+F11) step through the code.

![Paused at a breakpoint: the current line highlighted, with the call stack and variables](shot:debugger)

## Git

The Git panel shows changed files; tap one to see what changed. Write a message and
**Commit**, then **Push** or **Pull**.

## Libraries and documentation

The **Libraries** panel installs Pulse libraries (FHIR, terminology, pharmacy and more) with
one tap. The **Docs** panel has this whole guide, the specification and each installed
library's README, inside Argon.

![The Docs panel: the Pulse guide inside Argon](shot:docs)

## AI and the coding agent

On a computer with an AI key set in the terminal (never in Argon itself):

- **AI** (Ctrl+K) changes the selected code as you describe; Pulse checks the result before
  you see it, and nothing changes until you press Accept.
- **Agents** start coding agents that write, check and test Pulse for you; you accept or
  reject each changed file.
- On an error, the coding friend's **Ask the AI to fix it** hands the error to the AI.

## On a phone

On a phone the areas become pages: **Files, Code, Simulator, Output** along the bottom. A
row of symbol keys sits above the keyboard, and its first key, **...**, opens the code
actions menu, so everything in this chapter works without keyboard shortcuts.

![Argon on a phone](shot:phone)

## Keys

| Keys | Action |
| :--- | :--- |
| Ctrl+S | save |
| Ctrl+Enter | run |
| Ctrl+Space | suggestions |
| Ctrl+/ | comment or uncomment lines |
| Ctrl+F | find and replace |
| F12 / Shift+F12 / F2 | go to definition / find uses / rename |
| Ctrl+. | quick fix |
| F1 | coding friend: explain the first error |
| Ctrl+K | ask the AI to change the selected code |
| F9 / F5 | breakpoint / debug or continue |
| F10 / F11 / Shift+F11 | next line / step into / step out |
