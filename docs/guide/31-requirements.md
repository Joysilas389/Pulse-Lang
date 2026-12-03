# 31. Requirements, hazards and traceability

Medical software is judged not only by whether it works, but by whether you can **show** that
it does. Standards such as IEC 62304 (software in medical devices) ask for a chain of
evidence: what the software must do, which code does it, which test proves it, and which
dangers each requirement protects against. In most languages that chain lives in a
spreadsheet that drifts away from the code. In Pulse it lives in the code, and Pulse checks it
before anything runs.

| You write | It means |
| :--- | :--- |
| `requirement NAME "what must be true" risk high;` | something the software must do (risk `low`, `medium` or `high`) |
| `hazard NAME "the harm" severity critical mitigated by A, B;` | a danger, and the requirements that control it (severity `minor`, `serious` or `critical`) |
| `function ... satisfies NAME { }` | this code does it (also on methods, agent functions and classes) |
| `test "..." verifies NAME { }` | this test proves it |

## A traced dose calculator

```pulse
requirement DOSE_RATE "A paracetamol dose is 15 mg/kg" risk high source "WHO Model Formulary for Children";
requirement DOSE_CAP "A single dose is never above 1 g" risk high;
hazard OVERDOSE "Liver damage from too much paracetamol" severity critical mitigated by DOSE_RATE, DOSE_CAP;

function dose(kg weight): mg satisfies DOSE_RATE, DOSE_CAP {
    return min(weight * 15 mg/kg, 1000 mg);
}

test "children get 15 mg/kg" verifies DOSE_RATE {
    assert dose(16 kg) == 240 mg;
}

test "adults are capped at 1 g" verifies DOSE_CAP {
    assert dose(90 kg) == 1000 mg;
}

echo dose(16 kg);
```

```output
240 mg
```

The requirements and the hazard never run; they are there to be checked. The program runs as
before.

## Pulse checks the chain

Leave out the second test, and Pulse refuses to run the program, because `DOSE_CAP` would
be a promise nobody has checked:

```pulse
requirement DOSE_CAP "A single dose is never above 1 g" risk high;

function dose(kg weight): mg satisfies DOSE_CAP {
    return min(weight * 15 mg/kg, 1000 mg);
}

echo dose(16 kg);
```

```output
example.pulse:1:1: error [TraceError] requirement DOSE_CAP has no test: no test says 'verifies DOSE_CAP'
      1 | requirement DOSE_CAP "A single dose is never above 1 g" risk high;
        | ^
        = hint: add a test that checks it: test "..." verifies DOSE_CAP { assert ...; }

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain TraceError
```

The same happens when no code says `satisfies` a requirement, when a hazard has nothing
after `mitigated by`, and when a name is misspelt:

```pulse
requirement DOSE_CAP "A single dose is never above 1 g" risk high;
hazard OVERDOSE "Liver damage" severity critical mitigated by DOSE_CAPP;

function dose(kg weight): mg satisfies DOSE_CAP {
    return min(weight * 15 mg/kg, 1000 mg);
}

test "adults are capped at 1 g" verifies DOSE_CAP {
    assert dose(90 kg) == 1000 mg;
}
```

```output
example.pulse:2:63: error [NameError] unknown requirement 'DOSE_CAPP'
      2 | hazard OVERDOSE "Liver damage" severity critical mitigated by DOSE_CAPP;
        |                                                               ^
        = hint: did you mean 'DOSE_CAP'?

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NameError
```

A critical hazard must be controlled by requirements you take seriously: if every
requirement that mitigates it is marked `risk low`, Pulse asks you to raise it.

## The traceability matrix

`pulse trace` runs the tests and prints the whole chain: each requirement, the code that
satisfies it, the tests that verify it and whether they passed, and each hazard with whether
everything that controls it is verified.

<!-- run: trace -->
```pulse
requirement DOSE_RATE "A paracetamol dose is 15 mg/kg" risk high source "WHO Model Formulary for Children";
requirement DOSE_CAP "A single dose is never above 1 g" risk high;
requirement SHOWN_IN_MG "Doses are shown in mg";
hazard OVERDOSE "Liver damage from too much paracetamol" severity critical mitigated by DOSE_RATE, DOSE_CAP;

function dose(kg weight): mg satisfies DOSE_RATE, DOSE_CAP, SHOWN_IN_MG {
    return min(weight * 15 mg/kg, 1000 mg);
}

test "children get 15 mg/kg" verifies DOSE_RATE, SHOWN_IN_MG {
    assert dose(16 kg) == 240 mg;
}

test "adults are capped at 1 g" verifies DOSE_CAP {
    assert dose(90 kg) == 1000 mg;
}
```

```output
Traceability for example.pulse

Requirements (3)
  DOSE_CAP  [high risk]  verified
      A single dose is never above 1 g
      satisfied by function dose (line 6, example.pulse)
      verified by test "adults are capped at 1 g": passed
  DOSE_RATE  [high risk]  verified
      A paracetamol dose is 15 mg/kg  (source: WHO Model Formulary for Children)
      satisfied by function dose (line 6, example.pulse)
      verified by test "children get 15 mg/kg": passed
  SHOWN_IN_MG  [medium risk]  verified
      Doses are shown in mg
      satisfied by function dose (line 6, example.pulse)
      verified by test "children get 15 mg/kg": passed

Hazards (1)
  OVERDOSE  [critical]  controlled
      Liver damage from too much paracetamol
      mitigated by DOSE_RATE, DOSE_CAP

All requirements verified and all hazards controlled.
```

If a test fails, its requirement is reported as **NOT VERIFIED**, the hazards it controls as
**NOT CONTROLLED**, and `pulse trace` ends with exit code 2, so a build server can stop a
release. `pulse trace file.pulse --md matrix.md` also writes the matrix as a Markdown table
to hand to an auditor or attach to a release.

## Where the links can go

- `satisfies` goes after a function's return type (and after `for "Doctor"` on an api
  function), on methods and agent functions the same way, and on a class after its name:
  `class Pump satisfies FLOW_LIMIT { ... }`. A state machine takes it the same way:
  `machine Bundle satisfies BUNDLE_ORDER { ... }`.
- `verifies` goes after a test's name.
- Requirements and hazards can live in an imported file, for example `requirements.pulse`,
  so the list can be reviewed on its own.

## Try it

1. Change the cap in `dose` to `1500 mg`. Which requirement does `pulse trace` report, and
   which hazard?
2. Mark `DOSE_RATE` and `DOSE_CAP` as `risk low`. What does Pulse say about `OVERDOSE`?
3. Add a requirement for the daily maximum (60 mg/kg in 24 hours), a function that satisfies
   it and a test that verifies it.

Next: [32. Safety from the server to the device](32-server-to-device.md)
