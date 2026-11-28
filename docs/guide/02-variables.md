# 2. Variables and constants

## A variable is a named box

A **variable** keeps a value under a name, so you can use it later. Make one with `var`:

```pulse
var temperature = 38.6 degC;
var ward = "Paediatrics";
var beds = 12;

echo temperature;
echo ward;
echo beds;
```

```output
38.6 degC
Paediatrics
12
```

`degC` is a unit: degrees Celsius. Chapter 3 is all about units.

`let` means the same as `var`. Use whichever you like:

```pulse
let heartRate = 128 bpm;
echo heartRate;
```

```output
128 bpm
```

## Putting values into text

Write a name between `{` and `}` inside double-quoted text, and Pulse puts the value
there. This is called **interpolation**:

```pulse
var bed = "A4";
var spo2 = 91 percent;
echo "Bed {bed}: SpO2 is {spo2}";
```

```output
Bed A4: SpO2 is 91 percent
```

You can also join text with `+`, as in Java: `echo "Bed " + bed;`.

## Changing a variable

Give a variable a new value with `=`. The old value is replaced:

```pulse
var temperature = 39.2 degC;
echo "Before paracetamol: {temperature}";
temperature = 37.9 degC;
echo "One hour later: {temperature}";
```

```output
Before paracetamol: 39.2 degC
One hour later: 37.9 degC
```

## Every value has a type

The **type** of a value says what kind of thing it is. Pulse works the type out from the
first value you give:

| Value | Type |
| :--- | :--- |
| `12`, `0.5` | `Number` |
| `38.6 degC`, `16 kg`, `240 mg` | a unit type: `degC`, `kg`, `mg` |
| `"Paediatrics"` | `Text` |
| `true`, `false` | `Bool` |

A variable keeps its type for life. You can't put text into a box made for a temperature:

```pulse
var temperature = 38.6 degC;
temperature = "high";
```

```output
example.pulse:2:15: error [TypeError] assignment to 'temperature': expected degC, got Text
      2 | temperature = "high";
        |               ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain TypeError
```

## Writing the type yourself

You can write the type before the name, as in Java. This makes your intention clear to
anyone reading the program:

```pulse
kg weight = 16 kg;
int age = 4;
String name = "Ama";
bool hasFever = true;
mg dose = 0.24 g;        // stored as mg, so 0.24 g becomes 240 mg

echo "{name}, {age} years, {weight}, fever: {hasFever}, dose {dose}";
```

```output
Ama, 4 years, 16 kg, fever: true, dose 240 mg
```

Java and PHP type names work: `int`, `double` and `float` are all `Number`; `String` is
`Text`; `bool` and `boolean` are `Bool`. Units are types too: `kg weight` is a weight in
kilograms.

The Pulse spelling puts the type after the name. It means the same thing:

```pulse
let weight: kg = 16 kg;
echo weight;
```

```output
16 kg
```

## Constants never change

Some values must never change while a program runs, such as a maximum daily dose. Make
them **constants** with `const`. By custom their names are in capitals:

```pulse
const MAX_DAILY = 60 mg/kg;
const int ADULT_AGE = 18;

echo "Maximum paracetamol a day: {MAX_DAILY}";
MAX_DAILY = 90 mg/kg;
```

```output
example.pulse:5:1: error [ConstError] 'MAX_DAILY' is a constant and cannot be changed
      5 | MAX_DAILY = 90 mg/kg;
        | ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain ConstError
```

Pulse refused the whole program, so not even the first `echo` ran. A clinical limit
can't be changed by accident.

## Good names

- Names start with a letter or `_`, then letters, digits or `_`: `dose2`, `max_daily`.
- Pick names that say what the value means: `weight`, not `w`.
- Two common styles: `heartRate` (Java) or `heart_rate` (Python and SQL). Pick one per
  program.
- PHP's `$` is allowed and ignored: `$dose` and `dose` are the same variable.

## Try it

1. Make variables for a child's name, age, weight and temperature, then print one
   sentence about the child.
2. Change the temperature and print the sentence again.
3. Make a constant `MAX_DOSE = 1 g` and try to change it. Read the error.

Next: [3. Numbers and units](03-numbers-and-units.md)
