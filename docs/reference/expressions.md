# Expressions and operators

## Operator precedence

From lowest to highest. Operators on the same line have the same precedence and group from left
to right.

| Precedence | Operators | Meaning |
| :--- | :--- | :--- |
| 1 (lowest) | `c ? a : b` | conditional |
| 1b | `x \|> f(...)` | pipeline: `f(x, ...)` ([details](engineering.md#the-pipeline-operator)) |
| 2 | `or`, `\|\|` | logical or |
| 3 | `and`, `&&` | logical and |
| 4 | `not` | logical not (Pulse style) |
| 5 | `==`, `!=`, `===`, `!==`, `<`, `<=`, `>`, `>=` | comparison |
| 6 | `+`, `-` | addition, subtraction, text joining |
| 7 | `*`, `/`, `%` | multiplication, division, remainder |
| 8 | `-x`, `!x` | negation, logical not (Java style: binds tighter than `==`) |
| 9 (highest) | `f(...)`, `x.name`, `x[i]`, `x.to(unit)` | call, member, index |

`match subject { ... }` is an expression too: see [match](engineering.md#match).

Use brackets when in doubt: `(500 mL) / (8 hours)`.

## Arithmetic

`+ - * / %` work on numbers and quantities, following the [unit rules](types.md#unit-rules).

**Errors**

- `UnitError` (before running): incompatible units.
- `ArithmeticError` (catchable): division or remainder by zero.

```pulse
echo 7 % 3;
echo 2 + 3 * 4;
echo (2 + 3) * 4;
echo 1 g - 250 mg;
try {
    var duration = 0 h;
    echo 500 mL / duration;
} catch (Exception e) {
    echo e;
}
```

```output
1
14
20
0.75 g
division by zero
```

## Comparison

`==` and `!=` work on values of the same type; `<`, `<=`, `>`, `>=` on numbers and quantities of
the same kind, dates, and `Text` (alphabetical, by character code). `===` and `!==` are
accepted and mean the same as `==` and `!=`: Pulse comparisons are always strict.

Numbers are equal when they agree to about 12 significant digits, so `0.1 + 0.2 == 0.3` is
true. Quantities are compared after conversion: `1 g == 1000 mg` is true.

```pulse
echo 0.1 + 0.2 == 0.3;
echo 1 g == 1000 mg;
echo 38.5 degC >= 38 degC;
echo "J18" < "K00";
echo date("2026-01-01") < date("2026-11-28");
```

```output
true
true
true
true
true
```

## Logical operators

`and`/`&&`, `or`/`||`, `not`/`!` take `Bool` values only; there is no "truthy" `0` or `""`.
`and` and `or` stop early: the right side is not evaluated when the left side decides.

```pulse
var t = 38.6 degC;
var hr = 150 bpm;
echo t >= 38 degC && hr > 140 bpm;
echo not (t < 38 degC) or false;
echo !(hr > 160 bpm);
```

```output
true
true
true
```

## Conditional expression

`condition ? a : b` gives `a` when the condition is true, otherwise `b`. Both sides must have
the same type.

```pulse
var score = 7;
String band = score >= 7 ? "high" : score >= 5 ? "medium" : "low";
echo band;
```

```output
high
```

## Text joining

`+` with `Text` on either side joins text. The other side may be a number, quantity, `Bool`,
enum value, date, code, list, set or map; it is written as `print` would show it.

```pulse
echo "Temp: " + 38.5 degC;
echo "5" + 1;
echo "Beds: " + ["A1", "A2"];
```

```output
Temp: 38.5 degC
51
Beds: [A1, A2]
```

## Calls and arguments

Arguments are positional or named; positional ones come first. Objects are always built with
named fields. `new` before a class name is optional.

```pulse
function mg dose(kg weight, mg/kg rate = 15 mg/kg) {
    return weight * rate;
}
class Child {
    String ward;
    kg weight;
}
echo dose(16 kg);
echo dose(16 kg, 10 mg/kg);
echo dose(rate: 10 mg/kg, weight: 20 kg);
var c = new Child(ward: "B", weight: 12 kg);
var d = Child(weight: 14 kg, ward: "C");
echo c.weight + d.weight;
```

```output
240 mg
160 mg
200 mg
26 kg
```

## Members and indexing

| Expression | Meaning |
| :--- | :--- |
| `obj.field` | a field of an object; `PHILeak` if it is a removed field of a `Deidentified` value |
| `obj.method(...)` | call a method |
| `list[i]` | the item at position `i`, from 0 (`IndexError` if there is none) |
| `map[key]` | the value for `key` (`KeyError` if there is none) |
| `Enum.value` | an enum value |
| `q.to(unit)` | a quantity in another unit of the same kind |

## Lambdas

```text
x -> expression
(Type x) -> expression
fn($x) => expression
```

Short functions written where they are used. They are allowed only as the argument of the list
methods `filter`, `map`, `any`, `all`, `count` and `sort_by` (see
[Collections](../api/collections.md#lambdas-filter-map-any-all-count-sort_by)).

## Assignment operators

`=`, `+=`, `-=`, `*=`, `/=`, `++` and `--` are statements, described in
[Statements](statements.md#assignment).
