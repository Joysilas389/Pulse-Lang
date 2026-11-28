# 7. Functions

A **function** is a named piece of work. You write it once and use it as often as you
like. Functions keep programs short and make each clinical rule live in exactly one place.

## Writing and calling a function

```pulse
function mg paracetamolDose(kg weight) {
    return weight * 15 mg/kg;
}

echo paracetamolDose(16 kg);
echo paracetamolDose(22 kg);
```

```output
240 mg
330 mg
```

Reading the first line from left to right:

- `function` starts a function.
- `mg` is the type of the answer it gives back: the **return type**.
- `paracetamolDose` is its name.
- `(kg weight)` is its **parameter**: the value it needs, with its type.

`return` sends the answer back to where the function was **called**.

## Three ways to write the same function

Pulse accepts Java style, PHP style and its own style. They mean exactly the same:

```pulse
function mg doseA(kg weight) { return weight * 15 mg/kg; }          // Java style
function doseB(kg $weight): mg { return $weight * 15 mg/kg; }       // PHP style
action doseC(weight: kg) -> mg { return weight * 15 mg/kg }         // Pulse style

echo doseA(16 kg);
echo doseB(16 kg);
echo doseC(16 kg);
```

```output
240 mg
240 mg
240 mg
```

This guide mostly uses the first style.

## Units in parameters and answers

Parameters and return values are converted to their declared unit, and the wrong
dimension is refused. Here a weight given in grams is converted to kg, and the answer is
converted to mg:

```pulse
function mg paracetamolDose(kg weight) {
    return weight * 0.015 g/kg;        // worked out in g, returned in mg
}
echo paracetamolDose(16000 g);
```

```output
240 mg
```

A height is not a weight, so this call is refused before anything runs:

```pulse
function mg paracetamolDose(kg weight) {
    return weight * 15 mg/kg;
}
echo paracetamolDose(150 cm);
```

```output
example.pulse:4:22: error [UnitError] argument 'weight' of paracetamolDose(): expected kg [mass], got cm [length]
      4 | echo paracetamolDose(150 cm);
        |                      ^
        = hint: dimensions must match; Pulse converts between units of the same dimension automatically

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

## Several parameters, defaults and names

A function can take several parameters. A parameter with a **default** may be left out:

```pulse
function mg dose(kg weight, mg/kg rate = 15 mg/kg, mg ceiling = 1 g) {
    return min(weight * rate, ceiling);
}

echo dose(16 kg);                          // rate and ceiling use their defaults
echo dose(16 kg, 10 mg/kg);                // rate given by position
echo dose(80 kg, ceiling: 500 mg);         // ceiling given by name
echo dose(weight: 20 kg, rate: 20 mg/kg);  // all by name
```

```output
240 mg
160 mg
500 mg
400 mg
```

Naming arguments (`ceiling: 500 mg`) makes calls easy to read and lets you skip the ones
in between. Positional arguments come first, then named ones.

## Functions that give nothing back

A function that only does something, such as printing, has the return type `void`:

```pulse
function void announce(String bed, String task) {
    echo "Bed {bed}: {task}";
}
announce("A3", "observations due");
announce("B1", "discharge letter");
```

```output
Bed A3: observations due
Bed B1: discharge letter
```

## Functions can call functions

```pulse
function Number bmi(kg weight, m height) {
    return weight / (height * height) / (1 kg/m^2);
}

function String bmiBand(kg weight, m height) {
    Number b = bmi(weight, height);
    if (b < 18.5) { return "underweight"; }
    if (b < 25) { return "healthy"; }
    if (b < 30) { return "overweight"; }
    return "obese";
}

echo round(bmi(70 kg, 1.75 m), 1);
echo bmiBand(70 kg, 1.75 m);
echo bmiBand(95 kg, 172 cm);
```

```output
22.9
healthy
obese
```

`bmi` divides by `1 kg/m^2` to turn the result into a plain number, as in chapter 3.
Notice that `172 cm` was converted to metres automatically.

Pulse checks that a function with a return type returns on **every** path. Forgetting the
last `return` above would be a `TypeError`, not a mystery at 3 a.m.

## Variables inside functions

Variables made inside a function exist only inside it. Two functions can each have their
own `b` without any clash. A function can use top-level constants.

Some words are **reserved**: Pulse uses them itself, so they can't be names. Examples are
`limit`, `if`, `for`, `class`, `agent`, `require` and `type`. Pulse tells you if you pick
one.

```pulse
const MAX_DAILY = 60 mg/kg;

function mg maxDaily(kg weight) {
    mg most = weight * MAX_DAILY;
    return most;
}
echo maxDaily(16 kg);
```

```output
960 mg
```

## Recursion: a function that calls itself

A function may call itself, as long as it has a case that stops. Here: how many doses fit
before a running total reaches a limit.

```pulse
function int dosesUntil(mg total, mg dose, mg ceiling) {
    if (total + dose > ceiling) { return 0; }
    return 1 + dosesUntil(total + dose, dose, ceiling);
}
echo dosesUntil(0 mg, 240 mg, 960 mg);
```

```output
4
```

## Lambdas: tiny functions written in place

A **lambda** is a short function without a name, written where it is used. Lambdas work
with the list methods `filter`, `map`, `any`, `all`, `count` and `sort_by`:

```pulse
List<degC> temps = [37.2 degC, 38.6 degC, 39.4 degC, 36.9 degC];

echo temps.filter(t -> t >= 38 degC);                 // keep only fevers
echo temps.map(t -> t - 37 degC);                     // change each one
echo temps.any(t -> t >= 39 degC);                    // is any high?
echo temps.all(t -> t < 40 degC);                     // are all below 40?
echo temps.count(t -> t >= 38 degC);                  // how many fevers?
echo temps.filter(fn($t) => $t < 37 degC);            // PHP style
temps.sort_by(t -> t);                                // sorts the list itself
echo temps;
```

```output
[38.6 degC, 39.4 degC]
[0.2 degC, 1.6 degC, 2.4 degC, -0.1 degC]
true
true
2
[36.9 degC]
[36.9 degC, 37.2 degC, 38.6 degC, 39.4 degC]
```

`sort_by` changes the list itself instead of giving back a new one, so it is used on its
own line. `t -> t >= 38 degC` reads "given `t`, answer whether `t` is at least 38 degC".

## Try it

1. Write `function mL bolus(kg weight)` that gives 20 mL/kg.
2. Add a parameter `mL/kg rate = 20 mL/kg` and call it with 10 mL/kg.
3. Use `filter` to keep heart rates above 160 bpm from a list.

Next: [8. Lists, maps, sets and queues](08-collections.md)
