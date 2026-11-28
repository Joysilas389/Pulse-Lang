# Numbers and maths

Functions on numbers and quantities. Functions marked **keeps units** work on any quantity
and give an answer in the same unit; the others need a plain `Number` (divide a quantity
by its unit first: `weight / 1 kg`).

| Function | Summary |
| :--- | :--- |
| [`round`](#round) | round to a number of decimals (keeps units) |
| [`floor`](#floor-and-ceil), [`ceil`](#floor-and-ceil) | round down or up to a whole number (keeps units) |
| [`abs`](#abs) | distance from zero (keeps units) |
| [`min`](#min-and-max), [`max`](#min-and-max) | smallest or largest value (keeps units) |
| [`sum`](#sum) | total of a list (keeps units) |
| [`range`](#range) | a list of whole numbers to loop over |
| [`sqrt`](#sqrt) | square root (units are halved: `sqrt(m2)` is `m`) |
| [`pow`](#pow) | a number to a power |
| [`ln`](#ln-exp-and-log10), [`exp`](#ln-exp-and-log10), [`log10`](#ln-exp-and-log10) | logarithms and the exponential |
| [`erf`](#erf-and-lgamma), [`lgamma`](#erf-and-lgamma) | error function and log-gamma, for statistics |
| [`random_int`](#random_int), [`shuffle`](#shuffle), [`random_seed`](#random_seed) | audited random numbers |

Arithmetic operators (`+ - * / %`) and unit conversion (`.to(unit)`) are described in the
language reference: [Expressions and operators](../reference/expressions.md) and
[Types and units](../reference/types.md).

---

## round

```text
round(x: Quantity, digits: Number = 0) -> Quantity
```

Rounds to `digits` decimals. Halves are rounded away from zero (`2.5` becomes `3`).

**Parameters**

- `x` (*Number or quantity*): the value.
- `digits` (*Number*, optional): how many decimals to keep. Default 0.

**Returns** the rounded value, in the unit of `x`.

**Errors**

- `TypeError` (before running): `x` is not a number or quantity.

**Example**

```pulse
echo round(37.86 degC, 1);
echo round(2.5);
echo round(16 kg * 15.333 mg/kg);
```

```output
37.9 degC
3
245 mg
```

## floor and ceil

```text
floor(x: Quantity) -> Quantity
ceil(x: Quantity) -> Quantity
```

`floor` rounds down to the whole number below, `ceil` rounds up to the whole number above.
Use `floor` when a dose must never be rounded up.

**Example**

```pulse
echo floor(247.9 mg);
echo ceil(2.1 mL);
echo floor(-1.5);
```

```output
247 mg
3 mL
-2
```

## abs

```text
abs(x: Quantity) -> Quantity
```

The value without its sign.

**Example**

```pulse
var change = 36.8 degC - 38.1 degC;
echo change;
echo abs(change);
```

```output
-1.3 degC
1.3 degC
```

## min and max

```text
min(a, b, ...) -> Quantity
max(a, b, ...) -> Quantity
```

The smallest or largest of two or more values. Values of the same kind in different units
are compared correctly (`1 g` is larger than `900 mg`). The answer is given in the unit of
the first value.

**Errors**

- `UnitError` (before running): the values are of different kinds (`mg` and `mL`).

**Example**

```pulse
var dose = 16 kg * 75 mg/kg;
echo min(dose, 1 g);
echo max(900 mg, 1 g);
```

```output
1000 mg
1000 mg
```

## sum

```text
sum(values: List<Quantity>) -> Quantity
```

The total of a list. Values in different units of the same kind are converted to the unit of
the first one. The sum of an empty list is `0`.

**Example**

```pulse
List<mg> doses = [240 mg, 0.25 g, 240 mg];
echo sum(doses);
List<mL> empty = [];
echo sum(empty);
```

```output
730 mg
0 mL
```

## range

```text
range(n: Number) -> List<Number>
range(a: Number, b: Number) -> List<Number>
```

`range(n)` gives `0, 1, ..., n-1`; `range(a, b)` gives `a, a+1, ..., b-1`. The end is not
included, as in Python.

**Errors**

- `LoopLimit`: more than 1,000,000 numbers.

**Example**

```pulse
foreach (range(3) as $i) {
    echo "dose " + (i + 1);
}
echo range(5, 8);
```

```output
dose 1
dose 2
dose 3
[5, 6, 7]
```

## sqrt

```text
sqrt(x: Quantity) -> Quantity
```

The square root. Units with even powers are halved, so the square root of an area is a
length. This is how body surface area formulas work.

**Errors**

- `ArithmeticError` (catchable): `x` is negative.

**Example**

```pulse
// Mosteller body surface area: sqrt(height (cm) x weight (kg) / 3600)
Number height = 110;
Number weight = 18;
echo round(sqrt(height * weight / 3600), 2);
echo sqrt(16);
```

```output
0.74
4
```

## pow

```text
pow(base: Number, exponent: Number) -> Number
```

`base` to the power `exponent`.

**Errors**

- `ArithmeticError` (catchable): the result is too large, is undefined (`pow(0, -1)`), or
  would be a complex number (a negative base with a fractional exponent).

**Example**

```pulse
echo pow(2, 10);
echo round(pow(1.75, 0.5), 3);
try {
    echo pow(-8, 0.5);
} catch (Exception e) {
    echo e;
}
```

```output
1024
1.323
pow() of a negative number to a fraction
```

## ln, exp and log10

```text
ln(x: Number) -> Number        natural logarithm
exp(x: Number) -> Number       e to the power x
log10(x: Number) -> Number     logarithm base 10
```

**Errors**

- `ArithmeticError` (catchable): `ln` or `log10` of a number that is not above 0, or an
  `exp` result too large to hold.

**Example**

```pulse
echo round(ln(exp(2)), 6);
echo log10(1000);
// pH from a hydrogen ion concentration of 40 nmol/L
echo round(-log10(0.00000004), 2);
```

```output
2
3
7.4
```

## erf and lgamma

```text
erf(x: Number) -> Number       the error function
lgamma(x: Number) -> Number    the natural log of the gamma function
```

Building blocks for statistics, such as the normal distribution and z-scores.
`lgamma` is undefined at 0 and negative whole numbers (`ArithmeticError`).

**Example**

```pulse
// probability that a z-score is below 1.96
var z = 1.96;
echo round(0.5 * (1 + erf(z / sqrt(2))), 4);
// log of 5! is lgamma(6)
echo round(exp(lgamma(6)));
```

```output
0.975
120
```

## random_int

```text
random_int(low: Number, high: Number) -> Number
```

A random whole number from `low` to `high`, both included. Every call is recorded in the
audit log with its result, so a randomisation can be checked afterwards.

**Errors**

- `DataError` (catchable): `low` or `high` is not a whole number, or `low > high`.

**Example**

```pulse
random_seed(7);
var a = random_int(1, 6);
echo a >= 1 && a <= 6;
```

```output
true
```

## shuffle

```text
shuffle(items: List<T>) -> List<T>
```

A shuffled copy of the list; the original is unchanged. The call is recorded in the audit log.

**Example**

```pulse
random_seed(2026);
List<Text> arms = ["A", "A", "B", "B"];
var order = shuffle(arms);
echo order.length;
echo arms;
```

```output
4
[A, A, B, B]
```

## random_seed

```text
random_seed(seed: Number) -> None
```

Starts the random sequence from `seed`, so the same program gives the same random numbers
every time. Use it in tests and in randomisation lists that must be reproducible. The seed is
recorded in the audit log.

**Example**

```pulse
random_seed(42);
var first = random_int(1, 100);
random_seed(42);
echo random_int(1, 100) == first;
```

```output
true
```
