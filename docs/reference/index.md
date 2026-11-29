# Language reference

The precise rules of the Pulse language: what a valid program is and what it means. Each page
has runnable examples whose output was produced by running them.

For a gentle introduction, read the [tutorial](../guide/00-start-here.md) first. For built-in
functions and methods, see the [built-in function reference](../api/index.md).

| Page | Covers |
| :--- | :--- |
| [Lexical structure](lexical.md) | program structure, comments, names, keywords, numbers, text literals and interpolation |
| [Types and units](types.md) | built-in types, units and the unit rules, nominal types, enums, generics, constants |
| [Expressions and operators](expressions.md) | precedence, arithmetic, comparison, logic, `?:`, text joining, calls, lambdas |
| [Statements](statements.md) | variables, assignment, `if`, `switch`, loops, `return`, `require`, `try`/`catch`/`finally`, `throw` |
| [Functions](functions.md) | declaring functions, parameters and defaults, named arguments, recursion, `api` functions |
| [Classes, protocols and objects](classes.md) | fields, `confidential`, `limit`, methods, inheritance, `super`, `private`, protocols |
| [Agents and the safety cage](agents.md) | agents, `because`, constraints, `signoff by`, reviews, proposal statuses |
| [Match, contracts, state machines, units, retry and pipelines](engineering.md) | `match` and band coverage, `requires`/`ensures`/`invariant`, `machine`, `unit`, `retry`, `\|>` |
| [Departments, events, tests and doc comments](declarations.md) | `department`, `on`/`emit`, `test`/`assert`, `///` |
| [Privacy rules](privacy.md) | what is confidential, outputs, de-identification, `declassify`, consent, secrets |
| [Modules and libraries](modules.md) | `import "file"`, `import library;`, the `ehr` module |
| [Error reference](../guide/23-error-reference.md) | every error kind: when it happens and how to fix it |

## Three styles, one language

Pulse accepts its own spelling, Java style and PHP style, mixed freely in one file. They mean
exactly the same thing and get every check. This reference shows the Java/PHP spelling first
and names the others.

| Pulse style | Java / PHP style |
| :--- | :--- |
| `let x = 5` | `var x = 5;`, `int x = 5;` |
| `action f(c: Child) -> mg { }` | `function mg f(Child c) { }`, `function f(Child $c): mg { }` |
| `name: Text` field | `String name;` |
| `and`, `or`, `not` | `&&`, `\|\|`, `!` |
| `self`, `none` | `this`, `null` |
| `else if` | `elseif` |
| `for x in xs { }` | `for (Child c : ward)`, `foreach ($xs as $x)` |
| `Child(name: "A")` | `new Child(name: "A")` |
| `print(x)` | `echo x;` |

## Two phases

Every program is checked as a whole before any of it runs. Errors found then (types, units,
privacy, the safety cage, invalid codes, limits on written values) stop the program with
nothing executed, exit code 1. Errors while running (a computed value outside a limit, a
failed `require`, bad data from a file) stop it at that line, exit code 2, unless they are
catchable and caught.

## The full specification

[SPEC.md](../SPEC.md) is the complete specification, including the version-by-version
additions. When this reference and the implementation disagree, that is a bug: please
[report it](https://github.com/Joysilas389/Pulse-Lang/issues).
