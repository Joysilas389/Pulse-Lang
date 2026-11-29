# The Pulse debugger

The debugger runs a program and pauses it at the lines you choose, so you can look at every
variable, check a value, and go on one line at a time. It works in three places:

| Where | How to start it |
| :--- | :--- |
| [Argon](ARGON.md#debugger) | tap a line number to add a breakpoint, then press **Debug** (or F5) |
| VS Code | install the [Pulse extension](EDITORS.md#visual-studio-code), click left of a line number, press F5 |
| The terminal | `pulse debug ward.pulse -b 7` |

All three use the same debugger inside Pulse, so they behave the same way.

## Words you will see

| Word | Meaning |
| :--- | :--- |
| **Breakpoint** | A line where the program pauses. A breakpoint on a blank line, a comment or a `}` moves down to the next line that does something. |
| **Continue** | Run until the next breakpoint (or the end). |
| **Next** (step over) | Run this line and pause on the next one. A function called on this line runs completely. |
| **Into** (step into) | Like Next, but if this line calls one of your functions, pause on that function's first line. |
| **Out** (step out) | Finish the current function and pause where it was called from. |
| **Call stack** | Which function is running, and which line called it, all the way back to the main program. |
| **Pause** | Stop a running program wherever it is (useful for a loop that never ends). |

## Patient data stays hidden

The debugger obeys the same privacy rules as the rest of Pulse. A variable that holds
confidential data shows as `<confidential>`, and records show their confidential fields as
`<redacted>`:

```
c = Child(name: <redacted>, weight: 16 kg)
```

Checking a value (`p c.name` in the terminal, the **value of** box in Argon, the Debug Console in
VS Code) is hidden in the same way. To see a confidential value, the program itself must
`declassify()` it with a reason, which goes in the audit log.

## In the terminal

```
pulse debug FILE [-b LINE]... [--mock ANSWERS.json]
```

With `-b` the program runs until it reaches one of those lines. Without `-b` it pauses on the
first line. At each pause you type a command:

| Command | Action |
| :--- | :--- |
| `c` | continue |
| `n` (or just Enter) | next line, stepping over calls |
| `s` | step into a function |
| `o` | step out of this function |
| `b 12` | add a breakpoint on line 12 (`b` alone lists them) |
| `d 12` | remove the breakpoint on line 12 |
| `l` | list the code around this line |
| `v` | show the variables |
| `p EXPR` | print the value of an expression, for example `p weight * 2` |
| `w` | where am I: the call stack |
| `q` | stop debugging |
| `h` | help |

For example, with this program in `dbg.pulse`:

```
class Child {
    confidential String name;
    kg weight;
}

function mg dose(kg weight) {
    var perKg = 15 mg/kg;
    return weight * perKg;
}

var c = new Child(name: "Ama Owusu", weight: 16 kg);
var total = 0 mg;
for (int i = 0; i < 2; i++) {
    total += dose(c.weight);
}
echo total;
```

a session looks like this (what you type follows `(pulse)`):

```
$ pulse debug dbg.pulse -b 7
Pulse debugger: running to line 7. Type h at a stop for help.
-> dbg.pulse:7  (breakpoint)
     7 | var perKg = 15 mg/kg;
(pulse) v
Local:
  weight = 16 kg
Program:
  c = Child(name: <redacted>, weight: 16 kg)
  total = 0 mg
(pulse) p weight * 2
32 kg
(pulse) w
  dose  (dbg.pulse:7)
  program  (dbg.pulse:14)
(pulse) n
-> dbg.pulse:8  (step)
     8 | return weight * perKg;
(pulse) c
-> dbg.pulse:7  (breakpoint)
     7 | var perKg = 15 mg/kg;
(pulse) c
480 mg
the program finished
```

A program with errors is not run: the debugger prints the errors, as `pulse check` would.

## Programs that ask questions

In Argon, `form()`, `choose()`, `pick()` and `confirm()` questions appear as small pop-up
boxes while you debug. In the terminal debugger and VS Code they are not supported yet: debug
those programs in Argon, or give the program its answers some other way while you debug.
`consult()` uses the real AI model unless you pass `--mock answers.json`
(see [mock answer files](cli.md#mock-answer-files)).

## For tool makers

- `pulse dap` is a [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/)
  server on standard input and output. Any editor with a DAP client can use it. Launch
  arguments: `program` (the file), `stopOnEntry` (true or false) and `mock` (an answers file).
- `pulse debug FILE --json` speaks one JSON object per line, which is what Argon uses.
  Events it prints: `started`, `stopped` (with `line`, `frames` and `scopes`), `breakpoints`,
  `value`, `output`, `ask`, `error` and `exited`. Commands it reads: `continue`, `next`, `step`,
  `out`, `pause`, `stop`, `breakpoints {lines, file}`, `evaluate {expr}` and `answer {value}`.
