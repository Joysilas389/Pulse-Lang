# 25. Matching values: `match` and proven bands

Medicine is full of tables. A respiratory rate of 9 to 11 scores 1 point, 12 to 20 scores
0, 21 to 24 scores 2. Blood glucose below 4 mmol/L is low. A child under 1 year is an
infant. Turning tables like these into `if` and `elseif` is easy to get wrong in two
silent ways:

- a **gap**: a value that no row covers (what does a rate of 11.5 score?), and
- an **overlap**: a value that two rows cover, where the order of the `if`s decides which
  one wins.

Both bugs have been found in real early-warning software. `match` writes a table as a
table, and Pulse **proves**, before the program runs, that every possible value lands in
exactly one row.

## A first match

`match` looks at one value, the *subject*, and gives back the value of the first arm whose
pattern fits. Each arm is `pattern -> value`:

```pulse
enum Triage { emergency, priority, queue }

var level = Triage.priority;
var wait = match level {
    emergency -> "see now"
    priority  -> "within 1 hour"
    queue     -> "within 4 hours"
};
echo wait;
```

```output
within 1 hour
```

`match` is an *expression*: it gives a value, so you can store it, return it, print it or
put it inside text. Arms are written one per line; a comma or semicolon between them also
works, so short matches fit on one line:

```pulse
var code = "R50.9";
echo "Coded as " + match code { "R50.9" -> "fever", "J18.9" -> "pneumonia", else -> "something else" };
```

```output
Coded as fever
```

`else -> value` catches everything the other arms don't. (`_ -> value` means the same, for
people who know Rust or Kotlin.)

## Several patterns in one arm

Separate patterns with commas. The arm fits if any of them fits:

```pulse
enum Rhythm { sinus, af, flutter, vt, vf, asystole }

function Text treatment(Rhythm r) {
    return match r {
        sinus             -> "monitor"
        af, flutter       -> "rate control, think about anticoagulation"
        vt, vf            -> "defibrillate"
        asystole          -> "CPR and adrenaline"
    };
}

echo treatment(Rhythm.af);
echo treatment(Rhythm.vf);
```

```output
rate control, think about anticoagulation
defibrillate
```

## Every case, or the program doesn't run

A match on an enum must handle every value, just like a `switch` (chapter 5). Forget one and
Pulse says which:

```pulse
enum Triage { emergency, priority, queue }

var level = Triage.queue;
echo match level {
    emergency -> "see now"
    priority  -> "within 1 hour"
};
```

```output
example.pulse:4:6: error [MissingCase] match on Triage has no arm for queue
      4 | echo match level {
        |      ^
        = hint: add the missing values, or an 'else -> ...' arm: a forgotten case is a silent clinical gap

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain MissingCase
```

The same goes for `Bool` (both `true` and `false`). Text can hold anything, so a match on
Text always needs an `else` arm.

## Ranges and comparisons

For numbers and quantities, a pattern can be a band instead of a single value:

| Pattern | Fits |
| :--- | :--- |
| `9 bpm .. 11 bpm` | 9 to 11, **both ends included** |
| `9 bpm ..< 12 bpm` | from 9 up to, **but not including**, 12 |
| `< 9 bpm` | below 9 |
| `<= 8 bpm` | 8 or below |
| `> 24 bpm` | above 24 |
| `>= 25 bpm` | 25 or above |

```pulse
function Text glucose_band(mmol/L g) {
    return match g {
        < 4 mmol/L                -> "low: treat hypoglycaemia"
        4 mmol/L ..< 7.8 mmol/L   -> "in range"
        7.8 mmol/L ..< 11 mmol/L  -> "high"
        >= 11 mmol/L              -> "very high: check ketones"
    };
}

echo glucose_band(3.2 mmol/L);
echo glucose_band(7.8 mmol/L);
echo glucose_band(15 mmol/L);
```

```output
low: treat hypoglycaemia
high
very high: check ketones
```

Notice that `4 mmol/L ..< 7.8 mmol/L` stops *just before* 7.8, and the next band starts *at*
7.8. Writing bands this way means they meet exactly, with no gap and no overlap, whatever
the decimals. That is the habit to learn from this chapter.

## Pulse proves the bands: gaps

Here is the respiratory-rate part of the NEWS2 early-warning score, written the way it is
printed on the paper chart, with whole numbers:

```pulse
function Number rr_points(breaths/min rr) {
    return match rr {
        <= 8 breaths/min                    -> 3
        9 breaths/min .. 11 breaths/min     -> 1
        12 breaths/min .. 20 breaths/min    -> 0
        21 breaths/min .. 24 breaths/min    -> 2
        >= 25 breaths/min                   -> 3
    };
}
echo rr_points(16 breaths/min);
```

```output
example.pulse:2:12: error [MissingCase] this match does not cover values above 8 breaths/min and below 9 breaths/min (for example 8.5 breaths/min)
      2 |     return match rr {
        |            ^
        = hint: close the gap (a band written a ..< b stops just before b, so the next band can start at b), or add an 'else -> ...' arm

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain MissingCase
```

The chart works for a nurse counting whole breaths, but a monitor that averages over a
minute can report 8.5 or 11.5, and no row says what that scores. An `if` chain would quietly
give whatever its last `else` gives. Pulse refuses to run it and names the first gap, with an
example value. The fix is to make each band stop where the next one starts:

```pulse
function Number rr_points(breaths/min rr) {
    return match rr {
        < 9 breaths/min                     -> 3
        9 breaths/min ..< 12 breaths/min    -> 1
        12 breaths/min ..< 21 breaths/min   -> 0
        21 breaths/min ..< 25 breaths/min   -> 2
        >= 25 breaths/min                   -> 3
    };
}
echo rr_points(8.5 breaths/min);
echo rr_points(11.5 breaths/min);
echo rr_points(16 breaths/min);
echo rr_points(30 breaths/min);
```

```output
3
1
0
3
```

## Pulse proves the bands: overlaps

Two bands that both cover a value are refused too, because then the order of the arms would
decide the answer, and someone reordering lines could change a patient's score:

```pulse
function Text bp_band(mmHg sbp) {
    return match sbp {
        < 90 mmHg             -> "low"
        90 mmHg .. 140 mmHg   -> "normal"
        140 mmHg .. 180 mmHg  -> "high"
        > 180 mmHg            -> "crisis"
    };
}
echo bp_band(140 mmHg);
```

```output
example.pulse:5:9: error [BandOverlap] 140 mmHg .. 180 mmHg overlaps 90 mmHg .. 140 mmHg: both match 140 mmHg
      5 |         140 mmHg .. 180 mmHg  -> "high"
        |         ^
        = hint: each value must belong to exactly one band; end one band where the next starts, e.g. 9 ..< 12 then 12 .. 20

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain BandOverlap
```

Is 140 normal or high? The table must say. Here `90 mmHg ..< 140 mmHg` would make 140 high.

## When the value can only be in a smaller range

A field with a `limit` (chapter 9) can never hold a value outside it, so a match on that
field only needs to cover the limit. Here `age` is limited to 0 to 18 years, so no arm is
needed for 40 or for -1:

```pulse
class Child {
    years age limit 0 years .. 18 years;
}

function Text age_group(Child c) {
    return match c.age {
        0 years ..< 1 years    -> "infant"
        1 years ..< 5 years    -> "pre-school"
        5 years ..< 12 years   -> "school age"
        12 years .. 18 years   -> "adolescent"
    };
}

echo age_group(new Child(age: 0.5 years));
echo age_group(new Child(age: 14 years));
```

```output
infant
adolescent
```

## Units convert, and must match

Bands may use any unit of the same kind as the subject; Pulse converts, exactly as it does
for `<` and `>`. Using a unit of a different kind is a `UnitError`:

```pulse
function Text weight_band(kg w) {
    return match w {
        < 2500 g          -> "low birth weight"
        2500 g ..< 4 kg   -> "normal"
        >= 4 kg           -> "large"
    };
}
echo weight_band(3.1 kg);
echo weight_band(2.2 kg);
```

```output
normal
low birth weight
```

## Band edges from constants

The edges of a band can be `const` values (chapter 2), so a threshold has one name and one
place where it is written. Pulse still proves the bands, because a constant is known before
the program runs:

```pulse
const HYPO = 4 mmol/L;
const TARGET_TOP = 10 mmol/L;

function Text sliding_scale(mmol/L g) {
    return match g {
        < HYPO                 -> "no insulin; treat the low"
        HYPO ..< TARGET_TOP    -> "usual dose"
        >= TARGET_TOP          -> "usual dose plus correction"
    };
}
echo sliding_scale(12.4 mmol/L);
```

```output
usual dose plus correction
```

A band edge that is only known while the program runs (a variable, or a field of an object)
is allowed too, but then Pulse can't prove the table is complete, so it asks for an `else`
arm.

## A complete NEWS2 score

The National Early Warning Score adds points for six observations. Each table becomes one
small match, and Pulse proves all of them before a single patient is scored:

```pulse
class Obs {
    breaths/min rr limit 0 breaths/min .. 80 breaths/min;
    percent spo2 limit 50 percent .. 100 percent;
    mmHg sbp limit 30 mmHg .. 300 mmHg;
    bpm hr limit 0 bpm .. 300 bpm;
    degC temp limit 25 degC .. 45 degC;
    Bool alert;
    Bool oxygen;
}

function Number news2(Obs o) {
    var rr = match o.rr {
        < 9 breaths/min                    -> 3
        9 breaths/min ..< 12 breaths/min   -> 1
        12 breaths/min ..< 21 breaths/min  -> 0
        21 breaths/min ..< 25 breaths/min  -> 2
        >= 25 breaths/min                  -> 3
    };
    var spo2 = match o.spo2 {
        < 92 percent               -> 3
        92 percent ..< 94 percent  -> 2
        94 percent ..< 96 percent  -> 1
        >= 96 percent              -> 0
    };
    var sbp = match o.sbp {
        < 91 mmHg             -> 3
        91 mmHg ..< 101 mmHg  -> 2
        101 mmHg ..< 111 mmHg -> 1
        111 mmHg ..< 220 mmHg -> 0
        >= 220 mmHg           -> 3
    };
    var hr = match o.hr {
        < 41 bpm             -> 3
        41 bpm ..< 51 bpm    -> 1
        51 bpm ..< 91 bpm    -> 0
        91 bpm ..< 111 bpm   -> 1
        111 bpm ..< 131 bpm  -> 2
        >= 131 bpm           -> 3
    };
    var temp = match o.temp {
        < 35.1 degC                -> 3
        35.1 degC ..< 36.1 degC    -> 1
        36.1 degC ..< 38.1 degC    -> 0
        38.1 degC ..< 39.1 degC    -> 1
        >= 39.1 degC               -> 2
    };
    var conscious = match o.alert { true -> 0, false -> 3 };
    var air = match o.oxygen { true -> 2, false -> 0 };
    return rr + spo2 + sbp + hr + temp + conscious + air;
}

function Text response(Number score) {
    return match score {
        0 ..< 1   -> "routine observations"
        1 ..< 5   -> "ward nurse to assess"
        5 ..< 7   -> "urgent review by a doctor"
        >= 7      -> "emergency response team"
        else      -> "check the score"
    };
}

var patient = new Obs(rr: 24 breaths/min, spo2: 93 percent, sbp: 98 mmHg, hr: 118 bpm,
                      temp: 38.6 degC, alert: true, oxygen: false);
var score = news2(patient);
echo "NEWS2 {score}: " + response(score);
```

```output
NEWS2 9: emergency response team
```

(The official chart also scores any single observation of 3 as at least "urgent"; that rule
is easy to add with another match. This example is for learning, not for clinical use.)

## match or switch?

| Use | When |
| :--- | :--- |
| `match` | you want a **value** out: a score, a band, a message. Ranges and proofs. |
| `switch` | you want to **do** several statements in each case (chapter 5). |

`if` is still the right tool for a single yes-or-no question.

## Summary

- `match subject { pattern -> value ... else -> value }` gives back a value.
- Patterns: a value, several values separated by commas, `a .. b` (both ends), `a ..< b`
  (up to, not including, `b`), `< x`, `<= x`, `> x`, `>= x`.
- Pulse proves that number bands never overlap (`BandOverlap`) and leave no gaps
  (`MissingCase`), and that enum and Bool matches handle every value.
- A field's `limit` shrinks what must be covered; `const` values can be band edges.
- Write bands as `a ..< b` followed by `b ..< c`: they always meet exactly.

Next: [26. Contracts: requires, ensures, invariant](26-contracts.md)
