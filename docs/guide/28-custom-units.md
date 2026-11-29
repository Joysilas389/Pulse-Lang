# 28. Your own units

Chapter 3 showed the units Pulse knows: mg, mL, mmHg, bpm and many more. Clinical work uses
others too: drops on a gravity drip set, tablets, puffs from an inhaler, kilocalories in a
feeding plan, milliequivalents of potassium. A `unit` declaration teaches Pulse a new unit,
and from then on it is checked exactly like the built-in ones.

## A unit made from another unit

A gravity infusion set with a drop factor of 20 delivers 20 drops in every millilitre, so
one drop is 0.05 mL. Drops are traditionally written `gtt` (from the Latin *guttae*):

```pulse
unit gtt = 0.05 mL;

function gtt/min drip_rate(mL volume, hours time) {
    return (volume / time).to(gtt/min);
}

echo drip_rate(1000 mL, 8 hours);
echo round(drip_rate(500 mL, 4 hours), 0);
echo (30 gtt/min).to(mL/hours);
```

```output
41.6667 gtt/min
42 gtt/min
90 mL/hours
```

Write `unit name = amount;`. The amount can use any unit Pulse already knows, including units
you declared above it. The new unit has the same kind (dimension) as the amount, so `gtt`
is a volume: it converts to and from mL and L, and it can't be added to a mass.

A drip set with another drop factor is a different unit. A paediatric microdrip set gives 60
drops per mL:

```pulse
unit gtt = 0.05 mL;
unit ugtt = 1 mL / 60;

var ordered = 50 mL/hours;
echo "macro drip: " + round(ordered.to(gtt/min), 1);
echo "micro drip: " + round(ordered.to(ugtt/min), 1);
```

```output
macro drip: 16.7 gtt/min
micro drip: 50 ugtt/min
```

(A neat fact the program just showed: on a microdrip set, drops per minute equal millilitres
per hour.)

## A new kind of thing to count

`unit name;` with no amount makes a new kind of unit that is not a mass, a volume or any
other kind. Tablets are a good example: 2 tablets is not a mass, and must never be added to
one, even though each tablet contains a mass of drug:

```pulse
unit tablet;

var strength = 500 mg/tablet;
var dose = 1 g;
var take = dose / strength;
echo take;
echo "Supply for 5 days at 4 times a day: " + take * 4 * 5;
```

```output
2 tablet
Supply for 5 days at 4 times a day: 40 tablet
```

The units worked themselves out: g divided by mg/tablet gave tablets. Now the safety part:

```pulse
unit tablet;

var tablets = 2 tablet;
var dose = 500 mg;
echo tablets + dose;
```

```output
example.pulse:5:14: error [UnitError] cannot add tablet [tablet] and mg [mass]
      5 | echo tablets + dose;
        |              ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

Each `unit name;` is its own kind, so puffs and tablets don't mix either:

```pulse
unit puff;
unit tablet;

var salbutamol = 2 puff;
var prednisolone = 8 tablet;
echo salbutamol;
echo salbutamol == prednisolone;
```

```output
example.pulse:7:17: error [UnitError] cannot compare puff [puff] and tablet [tablet]
      7 | echo salbutamol == prednisolone;
        |                 ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

## Energy for feeding plans

Pulse doesn't have energy units built in, but they can be made from the base units (one
kilocalorie is 4184 kg·m²/s²):

```pulse
unit kcal = 4184 kg*m^2/s^2;
unit kJ = 1000 kg*m^2/s^2;

function kcal/day energy_target(kg weight, kcal/kg/day per_kg) {
    return weight * per_kg;
}

var target = energy_target(68 kg, 25 kcal/kg/day);
echo target;
echo round(target.to(kJ/day), 0);

var feed = 1.5 kcal/mL;
echo "feed volume: " + round((target / feed).to(mL/day), 0);
```

```output
1700 kcal/day
7113 kJ/day
feed volume: 1133 mL/day
```

## Milliequivalents

For a singly charged ion such as potassium or sodium, 1 mEq is 1 mmol. Declaring it makes
prescriptions written in mEq read naturally while still converting to mmol:

```pulse
unit mEq = 1 mmol;

var kcl = 40 mEq;
var bag = 1 L;
echo (kcl / bag).to(mmol/L);
echo "rate over 4 hours: " + (kcl / 4 hours).to(mmol/hours);
```

```output
40 mmol/L
rate over 4 hours: 10 mmol/hours
```

Be careful: for a doubly charged ion (calcium, magnesium) 1 mmol is 2 mEq, so this unit is
only right for potassium, sodium, chloride and bicarbonate. A unit is a promise about what a
number means; give each meaning its own name.

## Units in a shared file

A unit declared in a file you import (chapter 20) can be used in the program that imports
it. This keeps a hospital's units in one place:

<!-- file: units.pulse -->
```pulse
unit gtt = 0.05 mL;
unit tablet;
unit puff;
```

```pulse
import "units.pulse";

echo 20 gtt/min * 1 hours;
echo (20 gtt/min * 1 hours).to(mL);
```

```output
1200 gtt
60 mL
```

## Rules

- `unit name = amount;` or `unit name;`, at the top level of a file (not inside a function
  or class).
- A unit can be used anywhere in the file that declares it and in every file that imports
  it, even above the declaration.
- The amount must be bigger than zero, and a plain number (`unit dozen = 12;`) makes a
  unit with no dimension, like `percent`.
- A unit can't have the name of a built-in unit (`unit mg = ...` is an error), and the same
  name can't be declared twice with different sizes.
- A unit's name, like all units, can't also be used as a variable name in the same place
  (chapter 3).

## Summary

- `unit gtt = 0.05 mL;` adds a unit of an existing kind that converts automatically.
- `unit tablet;` adds a new kind of count that never mixes with anything else.
- Declared units are checked like built-in ones: before the program runs.

Next: [29. Reliable code: retry and pipelines](29-reliability.md)
