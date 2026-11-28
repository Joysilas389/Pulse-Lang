# Departments, events, tests and doc comments

Top-level declarations other than classes, functions and agents.

## Departments

```text
department Name { staff "Role", "Role"; agents AgentName, ...; }
```

A department names the staff roles who act for it and the agents that work in it (they must
exist). Department names are values of the built-in enum `Department`, written `Name` or
`Department.Name`, so a misspelt department is a `NameError` and a `switch` over departments
must cover them all.

Declaring a department adds the class `Referral`, used by
[`refer`, `handover`, `inbox`, `accept`, ...](../api/teamwork.md).

```pulse
department Emergency   { staff "Nurse", "Doctor"; }
department Paediatrics { staff "Doctor", "Consultant"; }

echo Paediatrics;
switch (Department.Emergency) {
    case Emergency -> echo "front door";
    case Paediatrics -> echo "children";
}
```

```output
Paediatrics
front door
```

## Events

```text
on event(Type value[, List<Type> before]) [when condition] { ... }
emit event(value);
```

- `on` declares a **handler** at the top level. All handlers of one event take the same type.
- `before`, if declared, holds the earlier values of that event (oldest first, up to 100), for
  trends.
- `emit` runs every handler whose `when` condition is true, in the order they are written, then
  remembers the value. Handlers run one at a time; Pulse has no threads.
- Emitting an event with no handler is a `NameError`. Agents can't emit. Handlers that keep
  emitting each other are stopped after 20 levels (`LoopLimit`).
- Handlers usually raise [alerts](../api/teamwork.md#alert). Under `pulse serve`, handler
  history and active alerts persist between api calls, so live readings can arrive through an
  `api function` that emits them.

```pulse
class Reading {
    degC temperature;
}
on obs(Reading r, List<Reading> before) when before.length >= 2 {
    var a = before[before.length - 2].temperature;
    var b = before[before.length - 1].temperature;
    if (a < b && b < r.temperature) {
        alert("Temperature rising: {r.temperature}", level: "warning");
    }
}
foreach ([37.2 degC, 37.9 degC, 38.4 degC, 38.1 degC] as $t) {
    emit obs(new Reading(temperature: t));
}
```

```output
ALERT [warning] Temperature rising: 38.4 degC
```

## Tests

```text
test "name" { ... }
assert condition else "message";
assert throws "ErrorKind" { ... }
```

`test` blocks are skipped by `pulse run` and run by `pulse test file.pulse`, each on its own
(with a fresh clock and dose history), with top-level constants and declarations available.
A test passes when it finishes without an error.

<!-- run: test -->
```pulse
class Child {
    kg weight limit 2 kg .. 80 kg;
}
function mg dose(kg weight) { return weight * 15 mg/kg; }

test "15 mg/kg" {
    assert dose(16 kg) == 240 mg else "wrong dose";
}
test "impossible weights are refused" {
    var w = 100 kg;
    assert throws "PhysiologicalLimit" {
        var c = new Child(weight: w);
    }
}
```

```output
  PASS  15 mg/kg
  PASS  impossible weights are refused

2 passed, 0 failed
```

`pulse test` exits with code 1 if any test fails. See
[19. Testing and documentation](../guide/19-testing.md).

## Doc comments

`///` lines or a `/** ... */` block directly before a declaration document it.
`pulse doc file.pulse [-o out.md]` writes a Markdown clinical safety summary from them: the
confidential fields, limits, functions and their api roles, agents with their constraints and
reviews, protocols, enums, departments, events and tests.

<!-- run: check -->
```pulse
/// A child on the paediatric ward.
class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
}

/// Paracetamol: 15 mg/kg per dose, never more than 1 g.
function mg paracetamol(kg weight) {
    return min(weight * 15 mg/kg, 1 g);
}
```

```output
example.pulse: verified OK (units, PHI flow, safety cage)
```
