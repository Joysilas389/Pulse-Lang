# 19. Testing and documentation

Pulse checks a lot before running, but it can't know your clinical intentions. Does
`maxDaily` really give 60 mg/kg? Is a 160 kg child really refused? **Tests** answer those
questions automatically, every time you change the program.

## test and assert

A `test` block is a small check with a name. `assert` states something that must be
true:

<!-- run: test -->
```pulse
const MAX_DAILY = 60 mg/kg;

function mg maxDaily(kg weight) {
    return weight * MAX_DAILY;
}

test "maximum daily paracetamol is 60 mg/kg" {
    assert maxDaily(16 kg) == 960 mg;
    assert maxDaily(20 kg) == 1.2 g;          // units are compared properly
}

test "a small baby gets a small dose" {
    assert maxDaily(3.5 kg) < 250 mg else "3.5 kg should allow less than 250 mg a day";
}
```

```output
  PASS  maximum daily paracetamol is 60 mg/kg
  PASS  a small baby gets a small dose

2 passed, 0 failed
```

Run tests with `pulse test file.pulse`. `pulse run` skips them, so tests can live in the
same file as the program they check. Each test runs on its own, with top-level
constants available.

When a test fails, you see which one and why:

<!-- run: test -->
```pulse
function mg maxDaily(kg weight) {
    return weight * 90 mg/kg;     // a mistake
}

test "maximum daily paracetamol is 60 mg/kg" {
    assert maxDaily(16 kg) == 960 mg else "16 kg should allow 960 mg a day";
}
```

```output
  FAIL  maximum daily paracetamol is 60 mg/kg
        example.pulse:6:5: error [AssertionFailed] 16 kg should allow 960 mg a day
              6 |     assert maxDaily(16 kg) == 960 mg else "16 kg should allow 960 mg a day";
                |     ^

0 passed, 1 failed
```

## Testing that something is refused

Safety rules are the most important things to test. `assert throws "Kind" { ... }`
passes only if that error happens inside the braces:

<!-- run: test -->
```pulse
class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
}

test "impossible weights are refused" {
    var c = new Child(name: "Test", weight: 16 kg);
    assert throws "PhysiologicalLimit" { c.weight = 160 kg; }
}

test "mistyped codes from data are refused" {
    String typed = "8310-4";
    assert throws "DataError" { var code = LOINC(typed); }
}
```

```output
  PASS  impossible weights are refused
  PASS  mistyped codes from data are refused

2 passed, 0 failed
```

## Testing agents

Agents can be tested with fixed AI answers (`pulse test --mock answers.json file.pulse`)
or without AI at all, as here, by checking that the rules block what they should:

<!-- run: test -->
```pulse
class Child {
    confidential String name;
    kg weight;
}
agent DoseAgent {
    function mg propose(Deidentified<Child> c, mg/kg rate) {
        return c.weight * rate because "weight-based dose";
    }
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg";
    }
}

test "15 mg/kg is allowed" {
    var p = new DoseAgent().propose(new Child(name: "T", weight: 16 kg).deidentify(), 15 mg/kg);
    assert p.status == "pending_signoff";
}

test "20 mg/kg is blocked" {
    var p = new DoseAgent().propose(new Child(name: "T", weight: 16 kg).deidentify(), 20 mg/kg);
    assert p.status == "blocked";
    assert throws "SafetyCage" { signoff(p, by: "Nurse Test"); }
}
```

```output
  PASS  15 mg/kg is allowed
  PASS  20 mg/kg is blocked

2 passed, 0 failed
```

## Documentation comments

A comment that starts with `///`, or a block that starts with `/**`, directly above a
class, field, function, agent or protocol **documents** it:

<!-- run: check -->
```pulse
/** A child on the paediatric ward. */
class Child {
    /// Full name. Never leaves the hospital.
    confidential String name;
    /// Weight measured on admission.
    kg weight limit 2 kg .. 80 kg;
}

/// Suggests paracetamol doses. A nurse or doctor must approve each one.
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg";
    }
    /// Never more than 15 mg/kg in one dose.
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg";
    }
    signoff by "Nurse", "Doctor"
}
```

```output
example.pulse: verified OK (units, PHI flow, safety cage)
```

`pulse doc file.pulse` turns the program into a **clinical safety summary** in Markdown:
every confidential field, every physiological limit, every agent with its rules and who
may sign off, and every test. Clinical safety officers can review it without reading
code. (`pulse check` only verifies a program, and prints `verified OK` when it passes.)

## Logging

`log(message, level: "info")` writes a line for whoever runs the system (levels `debug`,
`info`, `warning`, `error`). It goes to the error stream, so it doesn't mix with the
program's real output, and to the audit log:

```pulse
log("ward round started", level: "info");
echo "Bed A1: stable";
log("bed A2 obs overdue", level: "warning");
```

```output
[INFO] ward round started
Bed A1: stable
[WARNING] bed A2 obs overdue
```

Logging confidential data doesn't compile: IT staff read logs.

## Random numbers for trials

Clinical trials allocate patients at random. `random_seed(n)` makes the sequence
repeatable (so an allocation can be checked later), `random_int(lo, hi)` gives a whole
number from lo to hi, and `shuffle(list)` gives a shuffled copy:

```pulse
random_seed(2026);
List<Text> arms = ["A", "B"];
for (int i = 1; i <= 6; i++) {
    echo "Participant {i}: arm {arms[random_int(1, 2) - 1]}";
}
echo shuffle(["P1", "P2", "P3", "P4"]);
```

```output
Participant 1: arm B
Participant 2: arm A
Participant 3: arm A
Participant 4: arm A
Participant 5: arm A
Participant 6: arm A
[P4, P2, P3, P1]
```

Five of six in arm A shows why trials use blocks: simple randomisation can be unbalanced in
small groups (the `trials` library's `randomisation_list` uses permuted blocks).

The generator is Pulse's own (xoshiro256**), not the computer's, so the same seed gives the
same allocation on Linux, macOS, Windows and Termux.

Every random call is written to the audit log. Agents can't use random numbers at all,
so an agent's advice is always repeatable.

## Try it

1. Write a test that `maxDaily(10 kg)` is `600 mg`.
2. Write a test that a 1 kg child is refused by a `limit 2 kg .. 80 kg`.
3. Run `pulse doc` on one of your programs and read the summary.

Next: [20. Modules and libraries](20-libraries.md)
