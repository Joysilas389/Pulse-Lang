# Types and units

Pulse is statically typed: every variable, field, parameter and result has a type known before
the program runs, and the checker refuses a value of the wrong type. Most of the time the type
is worked out for you (`var x = 16 kg;` is `kg`).

## Built-in types

| Type | Other spellings | Values | Example |
| :--- | :--- | :--- | :--- |
| `Number` | `int`, `integer`, `long`, `float`, `double`, `Integer`, `Double` | plain numbers | `3`, `0.75` |
| a unit type | | numbers with a unit | `mg`, `mg/kg`, `mL/hours`, `kg/m^2` |
| `Text` | `String`, `string` | text | `"Ama"` |
| `Bool` | `bool`, `boolean` | `true`, `false` | |
| `Date` | | calendar dates | `date("2026-11-28")` |
| `List<T>` | `ArrayList<T>` | ordered lists | `[1 mg, 2 mg]` |
| `Map<K, V>` | `HashMap<K, V>` | key to value; `K` is `Text` or `Number` | `{"am": 5 mg}` |
| `Set<T>` | | values without duplicates | `set(["a"])` |
| `Queue<T>` | | priority queue | `queue()` |
| `ICD10`, `ICD11`, `LOINC`, `SNOMED` | | checked clinical codes | `ICD10("J18.9")` |
| a class, enum or protocol name | | objects and enum values | `Patient` |
| `Deidentified<C>` | | a `C` object without its `confidential` fields | `p.deidentify()` |
| `Proposal<T>` | | an agent's proposed `T`, not yet approved | |
| `void` | | "returns nothing" (return types only) | |

`int` is another name for `Number`: Pulse has one number type. Whole-number rules (for example,
`random_int`) are checked where they matter.

Methods of each type are in the [built-in reference](../api/index.md): [Text](../api/text.md),
[collections](../api/collections.md), [dates and codes](../api/dates.md).

## Declaring types

```pulse
var a = 16 kg;                 // type worked out: kg
let b: mg = 0.25 g;            // Pulse style; converted to 250 mg
mg c = 0.25 g;                 // Java style
List<Text> beds;               // no value: an empty list
Number count;                  // no value: 0
echo a;
echo b;
echo c;
echo beds.length + count;
```

```output
16 kg
250 mg
250 mg
0
```

A variable declared Java-style without a value starts at the type's empty value: `0`, `""`,
`false`, `[]`, `{}` or `0 <unit>`. An empty `[]` or `{}` written as a value needs a declared
type, because there is nothing to work the type out from.

There is no implicit conversion between types, except between units of the same kind.
`"5" + 1` is `"51"` (text joining, see [Expressions](expressions.md#text-joining)), never `6`.

## Units

A **quantity** is a number with a unit. The unit is part of the type, so the checker knows
that `kg * mg/kg` is `mg` and refuses `kg + mL`.

| Kind | Units |
| :--- | :--- |
| mass | `kg`, `g`, `mg`, `mcg`, `ng` |
| length | `m`, `cm`, `mm` |
| volume | `L`, `dL`, `mL`, `uL` |
| time | `s`, `ms`, `min`, `h`, `hour`, `hours`, `day`, `days`, `week`, `weeks`, `month`, `months`, `year`, `years` |
| amount of substance | `mol`, `mmol`, `umol` |
| pressure | `Pa`, `kPa`, `mmHg`, `cmH2O` |
| frequency | `bpm` |
| biological activity | `IU` |
| temperature | `degC` |
| ratio | `percent` |
| counts | `breaths`, `beats` (so `22 breaths/min` is a rate, convertible to `bpm`) |
| money | `GHS`, `USD`, `EUR`, `GBP`, `NGN`, `KES` (each its own kind: currencies never mix) |

Compound units are written with `*`, `/` and `^`: `mg/kg`, `mL/kg/h`, `mmol/L`, `kg/m^2`,
`mcg/kg/min`. `month` and `year` are average lengths, for durations; use
`age_months`/`age_years` for ages.

`degC` has no conversion to other temperature scales. `percent` is a plain ratio
(`50 percent` is `0.5`).

### Unit rules

| Operation | Rule | Example |
| :--- | :--- | :--- |
| `+`, `-`, `%`, comparisons, `min`, `max` | both sides the same kind; the right side is converted to the left side's unit | `0.5 g + 250 mg` is `0.75 g` |
| `*`, `/` | units combine | `16 kg * 15 mg/kg` is `240 mg` |
| unit / same unit | a plain `Number` | `weight / 1 kg` |
| assignment, argument, field, return | converted to the declared unit | `mg d = 0.25 g;` is `250 mg` |
| `q.to(unit)` | explicit conversion; same kind only | `250 mg.to(g)` |
| quantity vs plain number | refused | `dose > 4000` when `dose` is `mg` |

Units cancel only **between** operands: `15 mg/kg` stays a ratio, it never becomes
`0.000015`.

```pulse
var weight = 16 kg;
var dose = weight * 15 mg/kg;
echo dose;
echo dose.to(g);
echo 0.5 g + 250 mg;
echo 1000 mL / (8 hours);
echo weight / 1 kg;
```

```output
240 mg
0.24 g
0.75 g
125 mL/hours
16
```

Mixing kinds is found before the program runs:

```pulse
var weight = 16 kg;
var volume = 250 mL;
echo weight + volume;
```

```output
example.pulse:3:13: error [UnitError] cannot add kg [mass] and mL [volume]
      3 | echo weight + volume;
        |             ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

## Nominal types

`type Name = unit;` makes a new type with the same unit but a different clinical meaning.
Two different nominal types can't be added, subtracted or compared, which catches swapped
values such as systolic and diastolic pressure.

- A plain quantity (`120 mmHg`) can be used where a nominal type is expected.
- `*`, `/` and `.to(unit)` give a plain quantity again.
- `SystolicBP(120 mmHg)` makes a value of the type explicitly.

```pulse
type SystolicBP = mmHg;
type DiastolicBP = mmHg;

SystolicBP sys = 120 mmHg;
DiastolicBP dia = 80 mmHg;
echo sys - dia;
```

```output
example.pulse:6:10: error [NominalTypeError] cannot mix SystolicBP and DiastolicBP with '-'
      6 | echo sys - dia;
        |          ^
        = hint: they share a unit but measure different things

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NominalTypeError
```

## Enums

```text
enum Name { value1, value2, ... }
```

A type with exactly those values, written `Name.value`. Enum values compare only with `==` and
`!=`, and their order is the order written (used by [queues](../api/collections.md#queue)). In
JSON, CSV files and forms they are written as their names, in any capitalisation. A `switch`
over an enum without `default` must handle every value (`MissingCase`).

```pulse
enum Triage { emergency, priority, queue }

Triage t = Triage.priority;
echo t;
echo t == Triage.emergency;
switch (t) {
    case emergency -> echo "now";
    case priority -> echo "within 15 minutes";
    case queue -> echo "routine";
}
```

```output
priority
false
within 15 minutes
```

## Generic types

`List<T>`, `Map<K, V>`, `Set<T>`, `Queue<T>`, `Deidentified<C>` and `Proposal<T>` take type
arguments. A list literal whose items are different classes takes the nearest shared parent
class or protocol as its item type.

## Deidentified&lt;C&gt; and Proposal&lt;T&gt;

`Deidentified<C>` is what `.deidentify()` returns: the same object without its `confidential`
fields. It is the only form of patient data an agent can receive. See
[Privacy rules](privacy.md).

`Proposal<T>` is what an agent function declared to return `T` gives back. It can't be used
as a `T`; it must pass the agent's constraints and be signed off and administered. See
[Agents](agents.md) and [the Proposal members](../api/agents.md#proposal).

## Constants

```text
const NAME = value;
const Type NAME = value;
```

A constant can't be changed (`ConstError`). Top-level constants are visible in every function,
agent and test, and may be declared in imported files.

```pulse
const MAX_DAILY = 60 mg/kg;
const int INFANT_MONTHS = 12;
echo 16 kg * MAX_DAILY;
```

```output
960 mg
```
