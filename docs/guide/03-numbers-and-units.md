# 3. Numbers and units

Units are what make Pulse different from almost every other language. In most languages
`16` is just 16. In Pulse, `16 kg` is a weight, and Pulse keeps track of that everywhere.

## Arithmetic

Pulse does the usual arithmetic: `+` add, `-` subtract, `*` multiply, `/` divide and `%`
remainder. Brackets go first, then `*` and `/`, then `+` and `-`, as you learned at school:

```pulse
echo 2 + 3 * 4;
echo (2 + 3) * 4;
echo 10 / 4;
echo 17 % 5;
```

```output
14
20
2.5
2
```

## Numbers with units

Write a unit straight after a number to make a **quantity**:

```pulse
var weight = 16 kg;
var rate = 15 mg/kg;
var dose = weight * rate;
echo "Dose: {dose}";
```

```output
Dose: 240 mg
```

Pulse multiplied `kg` by `mg/kg`, and the `kg` cancelled out, leaving `mg`. You did not
have to tell it the answer was in milligrams. It worked it out, exactly as you would on
paper.

Some more:

```pulse
var volume = 500 mL;
var time = 4 hours;
echo "Drip rate: {volume / time}";

var bolus = 20 mL/kg * 18 kg;
echo "Fluid bolus: {bolus}";

var concentration = 120 mg / 5 mL;
echo "Volume to draw up for 240 mg: {240 mg / concentration}";
```

```output
Drip rate: 125 mL/hours
Fluid bolus: 360 mL
Volume to draw up for 240 mg: 10 mL
```

### Don't give variables unit names

A number followed by a unit on the same line is read as a quantity, and the unit can
continue with `/` and `*`. So `500 mL / h` is the rate *500 mL per hour*, even if you also
have a variable called `h`. Pulse spots the clash rather than guess:

```pulse
var h = 4 hours;
var rate = 500 mL / h;
```

```output
example.pulse:2:12: error [NameError] 'h' is both a variable and a unit here, and Pulse reads it as the unit
      2 | var rate = 500 mL / h;
        |            ^
        = hint: rename the variable (e.g. 'h_value'), or write it in brackets: (500 mL) / h

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NameError
```

Use names that say what they mean, such as `duration` or `infusionTime`, and the problem never
comes up.

## Converting

Units that measure the same thing (the same **dimension**) convert automatically. The
answer is in the unit on the left:

```pulse
echo 0.5 g + 250 mg;
echo 250 mg + 0.5 g;
echo 1.5 L - 200 mL;
```

```output
0.75 g
750 mg
1.3 L
```

Ask for a unit with `.to(...)`:

```pulse
var dose = 0.75 g;
echo dose.to(mg);
echo (90 min).to(hours);
echo (100 mmHg).to(kPa);
```

```output
750 mg
1.5 hours
13.3322 kPa
```

## Mixing things up is caught

You can't add a weight to a volume. In most languages this mistake would quietly give a
wrong number. In Pulse the program doesn't run:

```pulse
var weight = 16 kg;
var fluid = 240 mL;
var total = weight + fluid;
```

```output
example.pulse:3:20: error [UnitError] cannot add kg [mass] and mL [volume]
      3 | var total = weight + fluid;
        |                    ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

A variable with a written type checks the dimension too. A volume in `mL` can't go into
an `mg` box:

```pulse
mg dose = 16 kg * 15 mL/kg;
```

```output
example.pulse:1:17: error [UnitError] 'dose': expected mg [mass], got mL [volume]
      1 | mg dose = 16 kg * 15 mL/kg;
        |                 ^
        = hint: dimensions must match; Pulse converts between units of the same dimension automatically

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

Comparing works only between the same dimension, and a plain number has no unit, so
`dose > 4000` is refused when `dose` is in `mg`. Write `dose > 4000 mg` or `dose > 4 g`.

## The units Pulse knows

| What it measures | Units |
| :--- | :--- |
| mass | `kg g mg mcg ng` |
| length | `m cm mm` |
| volume | `L dL mL uL` |
| time | `s ms min h hour hours day days week weeks month months year years` |
| amount of substance | `mol mmol umol` |
| pressure | `Pa kPa mmHg cmH2O` |
| heart rate, frequency | `bpm` |
| biological activity | `IU` |
| temperature | `degC` |
| percentage | `percent` |
| counts | `breaths beats` (so `22 breaths/min` is a rate) |
| money | `GHS USD EUR GBP NGN KES` |

Combine them with `/`, `*` and `^`: `mg/kg`, `mL/hours`, `mmol/L`, `mg/kg/day`, `kg/m^2`.

Money never converts between currencies, because exchange rates change: `120 GHS + 5 USD`
is a `UnitError`.

## Rounding and helpers

These keep the unit:

```pulse
var dose = 16.3 kg * 15 mg/kg;
echo dose;
echo round(dose);
echo round(dose, 1);
echo format(dose, decimals: 2);
echo max(240 mg, 0.3 g);
echo min(240 mg, 0.3 g);
echo abs(-5 mmHg);
echo floor(2.7 mL);
echo ceil(2.1 mL);
```

```output
244.5 mg
245 mg
244.5 mg
244.50 mg
300 mg
240 mg
5 mmHg
2 mL
3 mL
```

`round` rounds the way you do on paper: 244.5 becomes 245. `max(240 mg, 0.3 g)` answers
in the first value's unit, so you see `300 mg`.

`sqrt` (square root) also keeps units, as long as the answer is a real unit:
`sqrt(4 m^2)` is `2 m`. The Mosteller body-surface-area formula takes the square root of
height times weight, which has no sensible unit, and Pulse notices:

```pulse
var height = 170 cm;
var weight = 65 kg;
echo sqrt(height * weight / 3600);
```

```output
example.pulse:3:27: error [UnitError] cannot take the square root of cm*kg [length·mass]
      3 | echo sqrt(height * weight / 3600);
        |                           ^
        = hint: make it a plain number first, e.g. sqrt(height / 1 cm * weight / 1 kg / 3600)

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

The hint says what to do. For a formula like this, remove the units on purpose and work
with plain numbers, as the formula intends:

```pulse
var height = 170 cm;
var weight = 65 kg;
var h = height / 1 cm;     // a plain number: 170
var w = weight / 1 kg;     // a plain number: 65
var bsa = sqrt(h * w / 3600);
echo "Body surface area: {round(bsa, 2)} m^2";
```

```output
Body surface area: 1.75 m^2
```

Dividing a quantity by `1` of its unit gives a plain number in that unit. That's the
honest way to say "from here on, this is just a number".

`pow(a, b)` raises a to the power b, and `ln`, `exp` and `log10` give logarithms. They work
on plain numbers, since the logarithm of 5 kg has no meaning. MELD and similar scores use
them:

```pulse
echo pow(2, 10);
echo round(ln(10), 3);
echo round(exp(1), 3);
echo log10(1000);
```

```output
1024
2.303
2.718
3
```

## Types with a clinical meaning

A systolic and a diastolic pressure are both in `mmHg`, but mixing them up is a serious
mistake. Give each its own type with `type`:

```pulse
type SystolicBP = mmHg;
type DiastolicBP = mmHg;

SystolicBP sys = 92 mmHg;
DiastolicBP dia = 58 mmHg;

echo "Pulse pressure: {sys.to(mmHg) - dia.to(mmHg)}";
if (sys < dia) { echo "impossible reading"; }
```

```output
example.pulse:8:9: error [NominalTypeError] cannot mix SystolicBP and DiastolicBP with '<'
      8 | if (sys < dia) { echo "impossible reading"; }
        |         ^
        = hint: they share a unit but measure different things

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NominalTypeError
```

`.to(mmHg)` on line 7 says "I know, treat these as plain pressures", so the pulse
pressure line is allowed. The comparison on line 8 isn't.

## Try it

1. Work out a 10 mL/kg fluid bolus for a 22 kg child.
2. Convert 1.2 g to mg, and 45 min to hours.
3. Try adding 5 mmol/L to 5 mg. Read the error.

Next: [4. Text](04-text.md)
