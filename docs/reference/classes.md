# Classes, protocols and objects

## Declaring a class

```text
class Name [extends | inherits Parent] [implements | follows Protocol, ...] {
    [private | protected] [confidential] Type field [limit low .. high] [fhir "source"] [= default];
    [private | protected] function ReturnType method(params) { ... }
}
```

Pulse-style fields are also accepted: `confidential name: Text`, `weight: kg limit 0.3 kg .. 400 kg`.

```pulse
class Patient {
    confidential String name;              // never reaches an output
    int age limit 0 .. 120;                // impossible values refused
    kg weight limit 0.3 kg .. 400 kg;
    String ward = "General";               // default value

    function String describe() {
        return "{this.age} years, {this.weight}, {this.ward}";
    }
}

var p = new Patient(name: "Ama Owusu", age: 34, weight: 61 kg);
echo p.describe();
p.ward = "Maternity";
echo p.ward;
```

```output
34 years, 61 kg, General
Maternity
```

## Fields

| Part | Meaning |
| :--- | :--- |
| `Type name` | a field; must be given when the object is built unless it has a default |
| `= value` | default value |
| `confidential` | protected health information: can never reach an output (see [Privacy rules](privacy.md)) |
| `limit low .. high` | physiological limits |
| `fhir "..."` | where `load_fhir` reads the value from (see [FHIR](../api/files.md#load_fhir)) |
| `private` / `protected` | usable only inside the class (and, for `protected`, its subclasses) |

**Limits** are checked every time a value is stored: when the object is built, when a field is
assigned, and when data is read from a file, form, JSON or an AI answer.

- A value written in the program outside the limit is a `LimitError` before running.
- A computed or loaded value outside the limit stops with `PhysiologicalLimit`, which can't be
  caught.

```pulse
class Child {
    kg weight limit 2 kg .. 80 kg;
}
var c = new Child(weight: 16 kg);
var factor = 10;
c.weight = c.weight * factor;
```

```output
example.pulse:6:1: runtime error [PhysiologicalLimit] Child.weight = 160 kg is outside the allowed range 2 kg .. 80 kg
      6 | c.weight = c.weight * factor;
        | ^
```

## Building objects

`new Class(field: value, ...)` or `Class(field: value, ...)`. Fields are always named. Values
are converted to the field's unit. Every field assignment afterwards is recorded in the audit
log, with confidential values written as `<redacted>`.

## Methods

Functions inside a class. `this` (Java, PHP) or `self` (Pulse) is the object, and fields are
always read through it: `this.age`, not `age`. A method can read and set the object's fields,
including private ones.

## Inheritance

`class Child extends Patient` (or `inherits`) gives `Child` every field and method of
`Patient`. A `Child` can be used wherever a `Patient` is expected. A method with the same name
replaces the parent's; `super.method(...)` (Java) or `parent::method(...)` (PHP) calls the
parent's version.

```pulse
class Patient {
    int age;
    function String describe() { return "{this.age} years"; }
}
class Child extends Patient {
    kg weight;
    function String describe() { return "child, " + super.describe() + ", " + this.weight; }
}
List<Patient> ward = [new Patient(age: 40), new Child(age: 4, weight: 16 kg)];
foreach ($ward as $p) {
    echo p.describe();
}
```

```output
40 years
child, 4 years, 16 kg
```

## Private members

The last line of this example reads a private field from outside the class, so the program
is refused before it runs:

```pulse
class Counter {
    private int reviews = 0;
    function void addReview() { this.reviews++; }
    function int count() { return this.reviews; }
}
var c = new Counter();
c.addReview();
echo c.count();
echo c.reviews;
```

```output
example.pulse:9:8: error [PrivateAccess] 'reviews' is private to Counter
      9 | echo c.reviews;
        |        ^
        = hint: read it through one of the class's functions

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PrivateAccess
```

## Protocols

```text
protocol Name {                       (or: interface Name)
    function ReturnType name(params);
}
class C implements Name { ... }       (or: follows Name)
```

A protocol lists functions without bodies. A class (or agent) that follows it must have each
function with the same parameter and return types (`ProtocolError`). A protocol can be used as
a type; calls go to the actual object's method.

```pulse
protocol WarningScore {
    function int score();
}
class PEWS implements WarningScore {
    int resp;
    function int score() { return this.resp > 40 ? 2 : 0; }
}
class NEWS2 implements WarningScore {
    int spo2;
    function int score() { return this.spo2 < 92 ? 3 : 0; }
}
List<WarningScore> scores = [new PEWS(resp: 48), new NEWS2(spo2: 95)];
foreach ($scores as $s) {
    echo s.score();
}
```

```output
2
0
```

## Enums

See [Types: enums](types.md#enums).

## Standard record types

`import ehr;` provides ready-made classes for electronic health records (`Patient`,
`Encounter`, `VitalSigns`, `Problem`, `Allergy`, `MedicationOrder`, `LabResult`, ...). See
[Modules](modules.md#the-ehr-module).
