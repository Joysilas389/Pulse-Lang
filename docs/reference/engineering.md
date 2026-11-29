# Match, contracts, state machines, units, retry and pipelines

The precise rules of the constructs added in version 2.7 for safety-critical engineering.
The tutorial chapters [25](../guide/25-match.md) to [30](../guide/30-worked-example.md)
introduce them with longer examples.

## match

```text
match SUBJECT {
    PATTERN [, PATTERN]... -> EXPRESSION
    ...
    [else -> EXPRESSION]          (or: _ -> EXPRESSION)
}
```

`match` is an expression. Arms are separated by line breaks, `,` or `;`. Inside an arm's
expression, an operator at the start of a new line begins the next arm, so write long arm
expressions on one line or in brackets.

| Pattern | Fits a subject `v` when |
| :--- | :--- |
| `e` | `v == e` (for an enum subject, a bare value name such as `emergency` means that value) |
| `a .. b` | `a <= v` and `v <= b` |
| `a ..< b` | `a <= v` and `v < b` |
| `< e`, `<= e`, `> e`, `>= e` | `v < e`, ... |

The subject is worked out once. Arms are tried in order and the first that fits gives the
value; the result type is the arms' common type (as for `?:`). Ranges and comparisons need a
number or quantity subject, and their bounds must have the subject's dimension; comparisons
convert units and use the same tolerance as `<` and `>`.

**Coverage, checked before running:**

- *Enum subject:* every value has an arm, or there is `else` (`MissingCase`). A value can
  appear only once (`BandOverlap`).
- *Bool subject:* `true` and `false` both have arms, or there is `else`.
- *Number or quantity subject* with value, range and comparison patterns whose bounds are
  number literals or top-level `const`s: no two patterns may share a value (`BandOverlap`),
  and without `else` the patterns must cover every number (`MissingCase`, naming the first
  gap and an example value). When the subject is a field with a constant `limit lo .. hi`,
  only `lo .. hi` must be covered. If any bound is not a constant, `else` is required.
- *Any other subject* (Text, dates, ...) needs `else`.

Taint: the result is confidential if the subject, a pattern or the chosen arm is.

```pulse
function Text band(mmol/L k) {
    return match k {
        < 3.5 mmol/L              -> "low"
        3.5 mmol/L .. 5.3 mmol/L  -> "normal"
        > 5.3 mmol/L              -> "high"
    };
}
echo band(5.3 mmol/L) + ", " + band(5.31 mmol/L);
```

```output
normal, high
```

## Contracts

```text
function TYPE NAME(PARAMS)
    requires CONDITION [else MESSAGE]
    ensures CONDITION [else MESSAGE]
    ...
{ BODY }

class NAME {
    invariant CONDITION [else MESSAGE];
}
```

Contracts are written after the parameter list and return type (all three function styles),
before the body; any number, in any order. Conditions are `Bool`; messages are `Text` and
may not contain confidential data.

- `requires` conditions are checked, in order, after the arguments are bound and converted,
  before the body runs. They may use the parameters and `this`.
- `ensures` conditions are checked whenever the function returns, after the return value
  is converted to the return type, with that value bound to `result` (only in functions that
  return a value). A function with `ensures` can't have a parameter named `result`.
- A class's invariants, with those of all its parent classes (parents first), are checked
  after an object is made with `Class(...)`, after every call of a non-`private` method of
  the object returns (after its `ensures`), and after an assignment to one of the object's
  fields made outside the class's own methods. Objects read from files, forms, JSON or saved
  records are not checked.
- A false contract stops the program with `ContractViolation` (not catchable). The message
  is `NAME: requires CONDITION` (the condition as written) or `NAME: MESSAGE`; `NAME` is the
  function, `Class.method` or, for invariants, the object's class.
- At a call whose arguments are number literals (or top-level `const`s), each `requires`
  that can be worked out from them is checked before running.
- Agent actions can't have contracts (`SafetyCage`).

## State machines

```text
machine NAME {
    states S1, S2, ...;                 the first state is the initial state
    final S, ...;                       optional
    event E[(PARAMS)]: S, ... -> T [when CONDITION] [{ BODY }]
    event E: * -> T;                    * = every state that is not final
    on enter S { BODY }
    FIELDS and FUNCTIONS, as in a class
}
```

A machine declares an enum `NAMEState` of its states and a class `NAME` with its fields and
functions plus:

| Member | |
| :--- | :--- |
| `state: NAMEState` | the current state; starts at the first state |
| `history: List<NAMEState>` | the states so far, the first state included |
| `can(Text event) -> Bool` | whether the event may happen in the current state (ignores `when`) |
| `is_final() -> Bool` | whether the current state is final |
| `E(PARAMS)` | one function per event, with no return value |

Calling an event: if the current state is not one of its source states, or its `when`
condition is false, it stops with `TransitionError` (catchable) and nothing changes.
Otherwise its block runs, `state` is set to the target (recorded in the audit log as a field
update), the target is added to `history`, and the target's `on enter` block runs.

Checked before running (`MachineError`): states listed once; `final`, event and `on enter`
states exist; event names are unique and differ from the machine's fields and functions;
`state`, `history`, `can` and `is_final` are not redefined; no event leaves a final state;
the initial state is not final; every state is reachable from the initial state; every
non-final state has an event leaving it; event blocks contain no `return`; `state` and
`history` are not assigned (also not inside the machine's functions) nor given to
`NAME(...)`. A literal argument of `can("...")` must be an event name (`NameError`).

## Unit declarations

```text
unit NAME = AMOUNT;        AMOUNT: a quantity, optionally * or / by numbers or quantities
unit NAME;                 a new base dimension NAME
```

Top level only. The unit is known in the whole file that declares it (also above the
declaration) and in every file that imports it. Its scale is the amount's value in base
units and its dimension the amount's dimension; `unit NAME;` has scale 1 and its own
dimension, so it combines only with itself. The amount must be positive. Redeclaring a
built-in unit, or declaring a name twice with different amounts, is a `UnitError`. Declared
units take part in every unit rule, conversion and printout like built-in units, on both
engines.

## retry

```text
retry COUNT times [every DELAY [backoff FACTOR]] { BODY } [else [(NAME)] { FALLBACK }]
```

`COUNT` is a plain number, a whole number of at least 1 (checked before running for a literal,
and with a `TypeError` when the retry starts otherwise), `DELAY` a time,
`FACTOR` a plain number. The body runs up to `COUNT` times. An attempt that ends with a
catchable error (as for `catch`) is followed, if attempts remain, by `wait(DELAY)` and the
delay is multiplied by `FACTOR`. After the last attempt fails, the error continues, or, with
`else`, the fallback runs with `NAME` bound to the error message. Errors that `catch` can't
handle stop at once. `break` and `continue` may not leave the body. Each caught attempt is an
`error_caught` audit entry and each wait a `clock` entry.

## The pipeline operator

| Expression | Is the same as |
| :--- | :--- |
| `x \|> f` | `f(x)` |
| `x \|> f(a, k: b)` | `f(x, a, k: b)` |
| `x \|> o.m(a)` | `o.m(x, a)` |
| `x \|> .m(a)` | `x.m(a)` |

`|>` has lower precedence than every operator except `? :` and groups from left to right:
`a + b |> f |> g(1)` is `g(f(a + b), 1)`. It is rewritten when the program is read, so the
calls are checked exactly as if written out.

```pulse
var doses = [240 mg, 250 mg, 500 mg];
echo doses |> sum |> format(decimals: 1);
echo "  Ama Mensah " |> .trim() |> .upper();
```

```output
990.0 mg
AMA MENSAH
```
