# 5. Making decisions

## True and false

A `Bool` value is either `true` or `false`. Comparisons give a `Bool`:

| Operator | Means |
| :--- | :--- |
| `==` | equal |
| `!=` | not equal |
| `<` `<=` | less than, less than or equal |
| `>` `>=` | greater than, greater than or equal |

```pulse
var temp = 38.4 degC;
echo temp >= 38 degC;
echo temp == 37 degC;
echo "Ama" != "Kojo";
```

```output
true
false
true
```

Combine them with `&&` (and), `||` (or) and `!` (not). The words `and`, `or` and `not`
work too:

```pulse
var temp = 38.4 degC;
var heartRate = 150 bpm;
var allergic = false;

echo temp >= 38 degC && heartRate > 140 bpm;
echo temp >= 39 degC || heartRate > 140 bpm;
echo !allergic;
echo not allergic and temp > 38 degC;
```

```output
true
true
true
true
```

## if, elseif, else

`if` runs a block of code only when a condition is true. The block is between `{` and
`}`:

```pulse
var temp = 38.4 degC;

if (temp >= 39 degC) {
    echo "High fever: review now";
} elseif (temp >= 38 degC) {
    echo "Fever: give an antipyretic";
} else {
    echo "No fever";
}
```

```output
Fever: give an antipyretic
```

Pulse tries each condition from the top and runs the first block whose condition is
true, then skips the rest. `else if` (Java) and `elseif` (PHP) both work. The brackets
round the condition are optional: `if temp >= 39 degC { ... }` is fine too.

The condition must really be a `Bool`. In PHP or JavaScript a `0` or an empty text counts
as false; in Pulse that's an error, because a clinical decision should never depend on a
guess about what "empty" means:

```pulse
int doses = 0;
if (doses) { echo "has doses"; }
```

```output
example.pulse:2:5: error [TypeError] condition must be Bool, got Number
      2 | if (doses) { echo "has doses"; }
        |     ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain TypeError
```

Write what you mean: `if (doses > 0)`.

## The short if: ? :

For choosing between two values, `condition ? a : b` is shorter:

```pulse
int score = 7;
String band = score >= 7 ? "high risk" : "low risk";
echo band;
```

```output
high risk
```

## Enums: a fixed set of choices

An **enum** is a type with a fixed list of values, such as triage levels. Pulse knows
every possible value, so it can check you've handled them all:

```pulse
enum Triage { emergency, priority, queue }

Triage t = Triage.priority;
echo t;
echo t == Triage.emergency;
```

```output
priority
false
```

## switch

`switch` picks a branch by value. Each `case` runs only its own code: there is no
accidental "fall-through" into the next case as in C or Java.

```pulse
enum Triage { emergency, priority, queue }

Triage t = Triage.emergency;
switch (t) {
    case emergency -> echo "Treat now";
    case priority -> echo "See within 15 minutes";
    case queue -> echo "Routine queue";
}
```

```output
Treat now
```

Now the safety part. Suppose someone adds a new triage level, `resuscitation`, and forgets
to update a switch. In most languages nothing happens until a resuscitation patient arrives
and gets no instruction. Pulse refuses to run:

```pulse
enum Triage { resuscitation, emergency, priority, queue }

Triage t = Triage.emergency;
switch (t) {
    case emergency -> echo "Treat now";
    case priority -> echo "See within 15 minutes";
    case queue -> echo "Routine queue";
}
```

```output
example.pulse:4:1: error [MissingCase] switch on Triage does not handle resuscitation
      4 | switch (t) {
        | ^
        = hint: handle every value, or add 'default -> ...': a forgotten case is a silent clinical gap

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain MissingCase
```

A switch on text or numbers can't list every possible value, so add `default` for
"anything else" (without it, an unmatched value simply does nothing). Several values can
share a case, and a case can run several lines in `{ }`. Java's colon style works too:

```pulse
String code = "R50.9";

switch (code) {
    case "R50.9", "R50.8" -> {
        echo "Fever";
        echo "Check for a source";
    }
    case "J18.9" -> echo "Pneumonia";
    default -> echo "Other diagnosis";
}

switch (code) {
    case "J18.9":
        echo "Pneumonia";
        break;
    default:
        echo "Not pneumonia";
}
```

```output
Fever
Check for a source
Not pneumonia
```

## Stopping when something is wrong: require

`require` checks a condition and stops the whole program if it is false. Use it for things
that must never happen:

```pulse
var weight = 16 kg;
mg dose = 400 mg;
require dose <= weight * 15 mg/kg else "dose is more than 15 mg/kg";
echo "Giving {dose}";
```

```output
example.pulse:3:1: runtime error [SafetyViolation] require failed: dose is more than 15 mg/kg
      3 | require dose <= weight * 15 mg/kg else "dose is more than 15 mg/kg";
        | ^
```

The program stopped before the `echo`. The `else` message says what went wrong. This is a
**runtime error**: the program was correct, but the data was not. Chapter 10 explains the
difference.

## Try it

1. Given a respiratory rate, print "fast breathing" when it is 40 breaths/min or more,
   else "normal".
2. Make an enum `Severity { mild, moderate, severe }` and a switch that prints advice for
   each.
3. Add a new value `critical` and see how Pulse points to the switch.

Next: [6. Loops](06-loops.md)
