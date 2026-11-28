# 9. Classes and objects (OOP)

So far each value has been a single thing: a weight, a name, a list. Real patients have
many details that belong together. **Object-oriented programming** (OOP) groups them.

- A **class** is a template, such as "a patient has a name, an age and a weight".
- An **object** is one real thing made from that template: Ama, 4 years old, 16 kg.
- **Fields** are the details each object holds.
- **Methods** are what the object can do, or answer.

This chapter covers all of OOP: classes, objects, fields, methods, `this`, validation,
encapsulation (`private`), inheritance (`extends`), overriding and `super`, polymorphism,
protocols (interfaces) and abstraction, and how OOP meets patient privacy.

## Your first class

```pulse
class Patient {
    String name;
    int age;
    kg weight;
}

var ama = new Patient(name: "Ama", age: 4, weight: 16 kg);
var kofi = new Patient(name: "Kofi", age: 40, weight: 72 kg);

echo ama.age;
echo kofi.weight;
echo ama;
```

```output
4
72 kg
Patient(name: Ama, age: 4, weight: 16 kg)
```

- `class Patient { ... }` declares the class and its fields, each with a type.
- `new Patient(...)` makes an object. Every field is given **by name**, so you can't mix
  up age and weight by putting them in the wrong order. `new` is optional:
  `Patient(name: ...)` is the same.
- `ama.age` reads a field with a dot.

Fields are written Java style (`int age;`) or Pulse style (`age: Number`). Both work.

## Default values

A field with a value after `=` is optional when making an object:

```pulse
class Admission {
    String bed;
    String ward = "General";
    int daysStayed = 0;
}

var a = new Admission(bed: "A4");
var b = new Admission(bed: "C1", ward: "Paediatrics");
echo "{a.bed} in {a.ward}, {a.daysStayed} days";
echo "{b.bed} in {b.ward}";
```

```output
A4 in General, 0 days
C1 in Paediatrics
```

Leaving out a field that has no default is an error. Every object is complete.

## Changing fields

```pulse
class Patient {
    String name;
    kg weight;
}
var p = new Patient(name: "Ama", weight: 16 kg);
p.weight = 16.4 kg;
p.weight += 200 g;
echo p.weight;
```

```output
16.6 kg
```

Every change to a field is written to the **audit log**, the record of who changed what
and when (chapter 15 shows it).

## Validation: limits

Pulse has no constructors. Instead, each field says what values are possible, and every
object is checked when it is made and whenever it changes. A `limit` gives the possible
range:

```pulse
class Child {
    String name;
    int age limit 0 .. 18;
    kg weight limit 0.3 kg .. 150 kg;
}

var c = new Child(name: "Ama", age: 4, weight: 16 kg);
echo "Made {c.name}";
c.weight = c.weight * 10;     // a typing slip: 160 kg
echo "never printed";
```

```output
Made Ama
example.pulse:9:1: runtime error [PhysiologicalLimit] Child.weight = 160 kg is outside the allowed range 0.3 kg .. 150 kg
      9 | c.weight = c.weight * 10;     // a typing slip: 160 kg
        | ^
```

A limit written as a fixed value in the program (`weight: 160 kg`) is caught before the
program runs (`LimitError`). A value worked out while running, as here, stops the program
at that line with `PhysiologicalLimit`. Either way, an impossible child never exists.

## Methods and this

A **method** is a function that belongs to a class. Inside it, `this` is the object the
method was called on (`self` works too):

```pulse
class Child {
    String name;
    int age;
    kg weight;
    degC temperature;

    function bool hasFever() {
        return this.temperature >= 38 degC;
    }

    function mg paracetamolDose() {
        return this.weight * 15 mg/kg;
    }

    function String summary() {
        return "{this.name}, {this.age} y, {this.weight}" + (this.hasFever() ? ", febrile" : "");
    }
}

var ama = new Child(name: "Ama", age: 4, weight: 16 kg, temperature: 38.9 degC);
var esi = new Child(name: "Esi", age: 7, weight: 21 kg, temperature: 36.8 degC);

echo ama.summary();
echo esi.summary();
echo ama.paracetamolDose();
```

```output
Ama, 4 y, 16 kg, febrile
Esi, 7 y, 21 kg
240 mg
```

The class keeps the data and the rules about that data together. Anyone using a `Child`
calls `paracetamolDose()` and never has to remember the 15 mg/kg rule.

## Encapsulation: private

`private` hides a field or method, so only the class's own methods can use it. Other
code must go through the methods you choose to offer. `protected` also lets subclasses
use it.

```pulse
class FluidChart {
    private mL total = 0 mL;

    function void give(mL volume) {
        require volume <= 500 mL else "one bolus can't be over 500 mL";
        this.total += volume;
    }

    function mL balance() { return this.total; }
}

var chart = new FluidChart();
chart.give(200 mL);
chart.give(150 mL);
echo chart.balance();
chart.total = 0 mL;
```

```output
example.pulse:16:7: error [PrivateAccess] 'total' is private to FluidChart
     16 | chart.total = 0 mL;
        |       ^
        = hint: change it through one of the class's functions

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PrivateAccess
```

Because `total` is private, the only way to change it is `give`, which checks the
volume. Nobody can quietly reset the chart.

## Inheritance: extends

A class can **inherit** from another: it gets all the parent's fields and methods and
adds its own. `extends` (Java and PHP) and `inherits` both work.

```pulse
class Patient {
    String name;
    int age;
    function String describe() { return "{this.name}, {this.age} years"; }
}

class Child extends Patient {
    String guardian;
    function bool isInfant() { return this.age < 1; }
}

var c = new Child(name: "Kojo", age: 0, guardian: "Efua");
echo c.describe();          // inherited from Patient
echo c.isInfant();          // Child's own
echo c.guardian;
```

```output
Kojo, 0 years
true
Efua
```

## Overriding and super

A subclass can **override** a method: write a method with the same name, and it replaces
the parent's for that subclass. Inside it, `super.method()` (Java) or `parent::method()`
(PHP) runs the parent's version, so you can add to it instead of repeating it:

```pulse
class Patient {
    String name;
    int age;
    function String describe() { return "{this.name}, {this.age} years"; }
}

class Child extends Patient {
    degC temperature;
    function String describe() {
        return super.describe() + ", temperature {this.temperature}";
    }
}

class Neonate extends Child {
    int gestationWeeks;
    function String describe() {
        return parent::describe() + ", born at {this.gestationWeeks} weeks";
    }
}

echo new Patient(name: "Kofi", age: 40).describe();
echo new Child(name: "Ama", age: 4, temperature: 38.9 degC).describe();
echo new Neonate(name: "Baby Mensah", age: 0, temperature: 36.6 degC, gestationWeeks: 34).describe();
```

```output
Kofi, 40 years
Ama, 4 years, temperature 38.9 degC
Baby Mensah, 0 years, temperature 36.6 degC, born at 34 weeks
```

## Polymorphism: one call, many behaviours

A `Child` *is a* `Patient`, so it can go wherever a `Patient` is expected. When you call a
method, the object's own version runs. This is called **polymorphism**:

```pulse
class Patient {
    String name;
    function String nextReview() { return "{this.name}: routine review in 3 months"; }
}
class Child extends Patient {
    function String nextReview() { return "{this.name}: growth check in 1 month"; }
}
class Pregnant extends Patient {
    int weeks;
    function String nextReview() { return "{this.name}: antenatal visit, {this.weeks} weeks"; }
}

List<Patient> clinic = [
    new Patient(name: "Kofi"),
    new Child(name: "Ama"),
    new Pregnant(name: "Akosua", weeks: 28),
];

foreach ($clinic as $p) {
    echo p.nextReview();
}
```

```output
Kofi: routine review in 3 months
Ama: growth check in 1 month
Akosua: antenatal visit, 28 weeks
```

The loop doesn't know or care what kind of patient each one is. Adding a new kind of
patient later needs no change to the loop.

## Protocols: interfaces and abstraction

A **protocol** lists methods that a class promises to have, without saying how. It is the
same idea as an *interface* in Java and PHP, and both `protocol` and `interface` work. The
name comes from medicine: a clinical protocol is an agreed way of doing something.

A class says which protocols it follows with `follows` or `implements`. Pulse checks that
every promised method is there with the right types. Code can then use the protocol as a
type, without knowing which class it has:

```pulse
/** Every early-warning score answers the same two questions. */
interface WarningScore {
    function int score();
    function String band();
}

class PEWS implements WarningScore {          // paediatric
    bpm heartRate;
    int respRate;
    function int score() {
        int s = 0;
        if (this.heartRate > 150 bpm) { s += 2; }
        if (this.respRate > 40) { s += 2; }
        return s;
    }
    function String band() { return this.score() >= 4 ? "urgent" : "routine"; }
}

class NEWS2 follows WarningScore {            // adult
    int respRate;
    percent spo2;
    function int score() {
        int s = 0;
        if (this.respRate >= 25) { s += 3; }
        if (this.spo2 <= 91 percent) { s += 3; }
        return s;
    }
    function String band() { return this.score() >= 5 ? "urgent" : "routine"; }
}

List<WarningScore> scores = [
    new PEWS(heartRate: 160 bpm, respRate: 48),
    new NEWS2(respRate: 18, spo2: 97 percent),
];
foreach ($scores as $s) {
    echo "score {s.score()}: {s.band()}";
}
```

```output
score 4: urgent
score 0: routine
```

If a class forgets a promised method, or gets its types wrong, Pulse refuses to run:

```pulse
interface WarningScore {
    function int score();
    function String band();
}
class Broken implements WarningScore {
    function int score() { return 0; }
}
```

```output
example.pulse:5:25: error [ProtocolError] Broken follows WarningScore but has no 'band'
      5 | class Broken implements WarningScore {
        |                         ^
        = hint: add: function band(...) as declared in protocol WarningScore

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain ProtocolError
```

Protocols are how Pulse does **abstraction**: the code that uses a `WarningScore` depends
only on the promise, not on the details.

## Enums and lists inside classes

Fields can have any type: enums, lists, maps, dates, codes, even other classes.

```pulse
enum Triage { emergency, priority, queue }

class Observation {
    bpm heartRate;
    degC temperature;
}

class Child {
    String name;
    Triage triage = Triage.queue;
    List<Observation> obs = [];
    function Observation latest() { return this.obs.last(); }
}

var c = new Child(name: "Ama", triage: Triage.priority);
c.obs.append(new Observation(heartRate: 150 bpm, temperature: 39.1 degC));
c.obs.append(new Observation(heartRate: 132 bpm, temperature: 38.2 degC));
echo "{c.name} ({c.triage}): {c.obs.length} sets of obs, latest HR {c.latest().heartRate}";
```

```output
Ama (priority): 2 sets of obs, latest HR 132 bpm
```

## OOP and patient privacy

This is where Pulse goes further than Java or PHP. Mark a field `confidential`, and Pulse
makes sure its value can never reach the screen, a file, a log, the web or an AI model:

```pulse
class Patient {
    confidential String name;
    int age;
}
var p = new Patient(name: "Ama Owusu", age: 4);
echo p.age;
echo p.name;
```

```output
example.pulse:7:8: error [PHILeak] confidential data reaches print()
      7 | echo p.name;
        |        ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

The whole of chapter 11 is about this.

## What Pulse leaves out, and why

| Feature in other languages | In Pulse |
| :--- | :--- |
| constructors | objects are built with named fields; `limit`s and defaults do the checking |
| `null` fields | every field always has a value: there is nothing to forget to check |
| `static` members | use top-level `const` values and functions |
| abstract classes | use a protocol |
| multiple inheritance | one parent class, any number of protocols |

## Try it

1. Make a class `LabResult` with a test name, a value in `mmol/L` and a normal range,
   and a method `isAbnormal()`.
2. Make `PotassiumResult extends LabResult` that overrides a `describe()` method and
   uses `super.describe()`.
3. Make a protocol `Dosable` with `function mg dose();` and two classes that follow it.

Next: [10. Errors](10-errors.md)
