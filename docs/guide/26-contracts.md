# 26. Contracts: `requires`, `ensures` and `invariant`

A function is a promise. `creatinine_clearance(age, weight, creatinine)` promises a sensible
clearance, but only if it is given a sensible age, weight and creatinine. Most languages
leave that promise in a comment that nobody checks. Pulse lets you write it as part of the
function, where it is checked every time, and where many broken promises are caught before
the program even runs. This idea is called *design by contract*; safety-critical languages
such as Ada/SPARK and Eiffel are built around it.

There are three kinds of promise:

| Write | It is | Who broke it if it fails |
| :--- | :--- | :--- |
| `requires cond` | what must be true when the function is **called** | the caller |
| `ensures cond` | what the function guarantees when it **returns** | the function |
| `invariant cond` | what is true of an **object** all the time | the class |

When a contract is broken, the program stops with `ContractViolation`. It can't be caught
with `try`, because a broken contract means the program itself is wrong, not that the data
was unusual.

## requires: a promise from the caller

`requires` lines go between a function's `)` (and return type) and its `{`:

```pulse
function mg paracetamol_dose(kg weight)
    requires weight > 0 kg
    requires weight <= 150 kg
{
    return min(weight * 15 mg/kg, 1 g);
}

echo paracetamol_dose(16 kg);
echo paracetamol_dose(70 kg);
```

```output
240 mg
1000 mg
```

If a call breaks a `requires` with values written in the program, Pulse finds it **before
running**, like a value outside a field's `limit`:

```pulse
function mg paracetamol_dose(kg weight)
    requires weight > 0 kg
    requires weight <= 150 kg
{
    return min(weight * 15 mg/kg, 1 g);
}

echo paracetamol_dose(16 kg);
echo paracetamol_dose(1600 kg);
```

```output
example.pulse:9:22: error [ContractViolation] paracetamol_dose() is called with (1600 kg), which breaks 'requires weight <= 150 kg'
      9 | echo paracetamol_dose(1600 kg);
        |                      ^
        = hint: the function promises to work only when its 'requires' conditions hold

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain ContractViolation
```

Someone typed 1600 instead of 16.00. Nothing ran: not even the first, correct line. When the
value only exists at run time, from a file or a form, the same check happens while running,
just before the function's first line:

```pulse
function mg paracetamol_dose(kg weight)
    requires weight > 0 kg
    requires weight <= 150 kg
{
    return min(weight * 15 mg/kg, 1 g);
}

var weights = [16 kg, 80 kg, 0 kg];
for (kg w : weights) {
    echo paracetamol_dose(w);
}
```

```output
240 mg
1000 mg
example.pulse:2:5: runtime error [ContractViolation] paracetamol_dose: requires weight > 0 kg
      2 |     requires weight > 0 kg
        |     ^
```

## Saying why

Add `else "message"` to explain the rule in clinical words. The message replaces the
condition in the error:

```pulse
function mL/min creatinine_clearance(years age, kg weight, umol/L creatinine)
    requires age >= 18 years else "Cockcroft-Gault is for adults; use the Schwartz formula for children"
    requires creatinine > 0 umol/L else "creatinine must be a measured value"
{
    var k = 1.23 mL/min * (140 - age / 1 years) * (weight / 1 kg);
    return k / (creatinine / 1 umol/L);
}

echo round(creatinine_clearance(70 years, 72 kg, 110 umol/L), 1);

var child_age = 12 years;
echo creatinine_clearance(child_age, 40 kg, 50 umol/L);
```

```output
56.4 mL/min
example.pulse:2:5: runtime error [ContractViolation] creatinine_clearance: Cockcroft-Gault is for adults; use the Schwartz formula for children
      2 |     requires age >= 18 years else "Cockcroft-Gault is for adults; use the Schwartz formula for children"
        |     ^
```

The adult's clearance is worked out; the child's call stops with the clinical reason. (Had
the age been written straight into the call, `12 years`, Pulse would have refused the
program before running, and shown the same reason.)

## ensures: a promise from the function

`ensures` is checked every time the function returns. The word `result` stands for the
value being returned (after it is converted to the return type):

```pulse
function mg/day daily_total(mg dose, Number times_a_day)
    requires times_a_day >= 1 and times_a_day <= 6
    ensures result <= 4 g/day else "more than 4 g in a day"
{
    return dose * times_a_day / 1 day;
}

echo daily_total(500 mg, 4);
echo daily_total(1 g, 6);
```

```output
2000 mg/day
example.pulse:3:5: runtime error [ContractViolation] daily_total: more than 4 g in a day
      3 |     ensures result <= 4 g/day else "more than 4 g in a day"
        |     ^
```

An `ensures` failure is the function's own fault: here, the function happily multiplies
whatever it is given. It is a safety net that catches the mistake at the place it happened,
instead of three functions later. A good habit is to write `ensures` for the one thing that
must never come out of a function, such as a dose above the maximum.

## invariant: always true of an object

An `invariant` in a class is a rule every object of the class keeps, all the time. Inside a
class, write the fields as `this.field` (or `self.field`):

```pulse
class InfusionBag {
    mL volume;
    mL given = 0 mL;
    invariant this.given >= 0 mL;
    invariant this.given <= this.volume else "more given than the bag holds";

    function void run(mL amount) {
        this.given += amount;
    }
    function mL left() {
        return this.volume - this.given;
    }
}

var bag = new InfusionBag(volume: 500 mL);
bag.run(200 mL);
echo bag.left();
bag.run(400 mL);
echo bag.left();
```

```output
300 mL
example.pulse:5:5: runtime error [ContractViolation] InfusionBag: more given than the bag holds
      5 |     invariant this.given <= this.volume else "more given than the bag holds";
        |     ^
```

Pulse checks a class's invariants:

1. when an object is made with `ClassName(...)`,
2. when any of its functions returns (except `private` ones, which are allowed to work
   step by step), and
3. when code outside the class changes one of its fields directly.

So the broken bag was caught at the exact call that broke it, not later when someone read
`left()`.

```pulse
class InfusionBag {
    mL volume;
    mL given = 0 mL;
    invariant this.given <= this.volume else "more given than the bag holds";
}

var bag = new InfusionBag(volume: 250 mL, given: 300 mL);
```

```output
example.pulse:4:5: runtime error [ContractViolation] InfusionBag: more given than the bag holds
      4 |     invariant this.given <= this.volume else "more given than the bag holds";
        |     ^
```

## Invariants are inherited

A subclass keeps every invariant of its parent and can add its own:

```pulse
class Prescription {
    mg dose;
    invariant this.dose > 0 mg;
}
class ChildPrescription extends Prescription {
    kg weight;
    invariant this.dose <= this.weight * 15 mg/kg else "over 15 mg/kg";
}

var ok = new ChildPrescription(dose: 240 mg, weight: 16 kg);
echo ok.dose;
var bad = new ChildPrescription(dose: 0 mg, weight: 16 kg);
```

```output
240 mg
example.pulse:3:5: runtime error [ContractViolation] ChildPrescription: invariant this.dose > 0 mg
      3 |     invariant this.dose > 0 mg;
        |     ^
```

## Contracts and methods

Methods can have `requires` and `ensures` too, and their conditions can read the object:

```pulse
class Syringe {
    mL capacity;
    mL drawn = 0 mL;

    function void draw(mL amount)
        requires amount > 0 mL
        requires this.drawn + amount <= this.capacity else "the syringe isn't big enough"
        ensures this.drawn <= this.capacity
    {
        this.drawn += amount;
    }
}

var s = new Syringe(capacity: 10 mL);
s.draw(4 mL);
s.draw(5 mL);
echo s.drawn;
s.draw(2 mL);
```

```output
9 mL
example.pulse:7:9: runtime error [ContractViolation] Syringe.draw: the syringe isn't big enough
      7 |         requires this.drawn + amount <= this.capacity else "the syringe isn't big enough"
        |         ^
```

## Contracts, require and limit

Pulse has several ways to say "this must be true". Each fits a different job:

| Tool | Checks | Use it for |
| :--- | :--- | :--- |
| `limit lo .. hi` on a field (ch. 9) | every value stored in that field | physiological ranges: age, weight, heart rate |
| `require cond else "..."` (ch. 15) | one place in the code; in agent rules it blocks a proposal | clinical rules, especially for AI proposals |
| `requires` / `ensures` | every call of one function | what a function needs, and what it guarantees |
| `invariant` | an object, all the time | relations between fields: given ≤ volume |
| `assert` (ch. 19) | in tests | checking your own expectations |

## Rules

- `requires` and `ensures` come after the parameters and return type, before `{`. You can
  write as many as you like; they are checked in order.
- `result` is only available in `ensures`, and only when the function returns a value. A
  function with `ensures` can't have a parameter called `result`.
- Contract messages, like all messages, can't contain confidential data (`PHILeak`).
- Agent actions can't have contracts: an agent's output is fenced in by `constraint` rules
  instead (chapter 15).
- A call whose arguments are written as numbers is checked before the program runs.
- A broken contract is a `ContractViolation`, which `try` can't catch.

## Summary

- `requires`: the caller's promise. `ensures`: the function's promise, with `result`.
  `invariant`: the object's promise.
- Broken promises stop the program at the place they were broken, and many are found
  before it runs.
- Contracts are documentation that can't go out of date: `pulse doc` and readers see them
  right on the function.

Next: [27. State machines](27-state-machines.md)
