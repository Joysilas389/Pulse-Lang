# Quick start

This page takes about ten minutes. It assumes Pulse is installed
([Installing Pulse](install.md)) and that `pulse version` works. If your system has no
`pulse` command, type `python -m pulse` (Windows: `py -m pulse`) wherever this page says
`pulse`.

## 1. Run a program

Create a file called `dose.pulse` in any text editor (Notepad, TextEdit, VS Code, nano ...)
and save it with this content:

```pulse
let weight = 18.5 kg
let dose = weight * 15 mg/kg
echo "Paracetamol for {weight}: {dose}"
echo "In grams: {dose.to(g)}"
```

Run it from a terminal in the same folder:

```sh
pulse run dose.pulse
```

```output
Paracetamol for 18.5 kg: 277.5 mg
In grams: 0.2775 g
```

Pulse worked out that `kg × mg/kg` is `mg`. Units are part of every number.

## 2. Let Pulse catch a mistake

Change the dose line so that it adds a weight to a volume by mistake:

```pulse
let weight = 18.5 kg
let dose = weight + 15 mL
echo dose
```

```output
example.pulse:2:19: error [UnitError] cannot add kg [mass] and mL [volume]
      2 | let dose = weight + 15 mL
        |                   ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

Nothing ran: Pulse checks the whole program first. `pulse explain UnitError` describes the
error and how to fix it.

## 3. Protect patient data

Mark identifying fields `confidential`. Pulse then refuses any path that would show them:

```pulse
class Patient {
    confidential name: Text
    age: Number
}

let p = Patient(name: "Ama Mensah", age: 54)
echo p.age
echo p.name
```

```output
example.pulse:8:8: error [PHILeak] confidential data reaches print()
      8 | echo p.name
        |        ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

## 4. Put an AI agent in the safety cage

An `agent` proposes; it never acts on its own. Every proposal needs a reason (`because`),
must pass the agent's constraints, and needs a person's `signoff` before `administer`:

```pulse
class Patient {
    confidential name: Text
    weight: kg
}

agent DosingAgent {
    action propose(p: Deidentified<Patient>) -> mg {
        return p.weight * 15 mg/kg because "15 mg/kg loading dose"
    }
    constraint ceiling(dose: mg) {
        require dose <= 2 g else "exceeds the 2 g ceiling"
    }
}

let dosing = DosingAgent()
let small = dosing.propose(Patient(name: "Kofi", weight: 20 kg).deidentify())
signoff(small, by: "Nurse Akua")
administer(small)

let big = dosing.propose(Patient(name: "Yaw", weight: 160 kg).deidentify())
echo big
```

```output
ADMINISTERED 300 mg (signed off by Nurse Akua)
Proposal(2400 mg, status: blocked, because: "15 mg/kg loading dose", violations: [ceiling: exceeds the 2 g ceiling])
```

## 5. Write a test

Save this as `dose_test.pulse`:

<!-- run: test -->
```pulse
function dose(weight: kg) -> mg {
    return weight * 15 mg/kg
}

test "15 mg/kg" {
    assert dose(20 kg) == 300 mg
}

test "a 2 kg baby" {
    assert dose(2 kg) == 30 mg
}
```

Run its tests:

```sh
pulse test dose_test.pulse
```

```output
  PASS  15 mg/kg
  PASS  a 2 kg baby

2 passed, 0 failed
```

## 6. Where to go next

| You want to | Read |
| :--- | :--- |
| Learn the language step by step | [The Pulse guide](../guide/00-start-here.md) |
| Look up a statement, type or operator | [Language reference](../reference/index.md) |
| Look up a built-in function | [Built-in function reference](../api/index.md) |
| See every command and option | [Command-line reference](../cli.md) |
| Use a ready-made clinical library | [Libraries](../LIBRARIES.md) |
| Edit and run Pulse in your browser | [Argon](../ARGON.md): run `argon` |
