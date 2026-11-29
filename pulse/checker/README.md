# The checker, part by part

The checker runs before any Pulse program and rejects unsafe ones. It is one class, `Checker`,
built from ten parts so each can be read and reviewed on its own:

| File | What it checks |
| :--- | :--- |
| `core.py` | the checker's state, scopes, diagnostics and the top-level `check()` |
| `declarations.py` | classes, protocols, methods, events, `api function`s, agents and reviews |
| `type_rules.py` | strict typing: what may be assigned to what, with no silent coercion |
| `unit_rules.py` | units: arithmetic and comparisons between quantities, conversions, your own units, limits |
| `privacy.py` | patient privacy: confidential data reaching outputs, AI or the network; `declassify` |
| `contracts.py` | `requires`, `ensures`, `invariant`, `assert` and `fail` |
| `match_rules.py` | `match`: every enum value handled, number bands with no gaps or overlaps |
| `statements.py` | variables, assignment, loops, `if`, `switch`, `try`, `return`, `retry` |
| `expressions.py` | names, literals, lists and maps, members, indexing, lambdas |
| `calls.py` | function and method calls, the standard library and the built-ins (`consult`, `signoff`, ...) |

`base.py` holds what every part shares: the built-in name tables and the symbol tables
(`Symbols`, `ClassInfo`, ...). `from pulse.checker import ...` works exactly as before.

State machines are checked in `pulse/machines.py` (every state reachable, no dead ends,
nothing leaving a final state), which also turns them into ordinary classes and methods that
the parts above then check.
