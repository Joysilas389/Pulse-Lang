# Statements

Pulse accepts three spellings for most statements: its own, Java style and PHP style. They mean
exactly the same thing, can be mixed in one file, and get every check. The examples use the
style most readers know first.

## Variables

```text
var name = expression;            let name = expression;        (type worked out)
Type name = expression;           let name: Type = expression;  (type declared)
Type name;                        (Java style: the type's empty value)
```

A name can be declared once per block; an inner block may declare a name that hides an outer
one. A variable keeps its type: assigning a value of another type is a `TypeError`.

## Assignment

| Statement | Meaning |
| :--- | :--- |
| `x = e;` | assign (the value is converted to `x`'s unit) |
| `obj.field = e;` | set a field: checked against its `limit` and recorded in the audit log |
| `list[i] = e;` | replace an item |
| `map[k] = e;` | add or replace an entry |
| `x += e;` `x -= e;` `x *= e;` `x /= e;` | update |
| `x++;` `x--;` `++x;` `--x;` | add or subtract 1 |

```pulse
var total = 0 mg;
total += 240 mg;
total += 0.25 g;
echo total;
int i = 0;
i++;
i *= 10;
echo i;
```

```output
490 mg
10
```

## if

```text
if (condition) { ... } elseif (condition) { ... } else { ... }
if condition { ... } else if condition { ... } else { ... }
```

The condition must be a `Bool`. `elseif` and `else if` are the same. Brackets around the
condition are optional; braces are required.

```pulse
var t = 38.4 degC;
if (t >= 39 degC) {
    echo "high fever";
} elseif (t >= 38 degC) {
    echo "fever";
} else {
    echo "no fever";
}
```

```output
fever
```

## switch

```text
switch (value) {
    case label -> statement;
    case label1, label2 -> { statements }
    default -> statement;
}
```

There is no fall-through: each case runs only its own statements. Java's colon style
(`case "x": ... break;`) is also accepted. Labels are values; when switching on an enum,
bare value names may be used. A switch over an enum without `default` must handle every
value (`MissingCase`). `break` and `continue` inside a switch belong to the surrounding loop.

```pulse
String code = "R50.9";
switch (code) {
    case "R50.9":
        echo "fever, unspecified";
        break;
    case "J18.9", "J15.9" -> echo "pneumonia";
    default -> echo "other";
}
```

```output
fever, unspecified
```

## Loops

```text
foreach ($list as $item) { ... }          PHP
foreach ($map as $key => $value) { ... }  PHP, over a map
for (Type item : list) { ... }            Java
for (item in list) { ... }                Pulse
for item in list { ... }                  Pulse
for (int i = 0; i < n; i++) { ... }       C style
while (condition) { ... }
```

`for ... in` over a `Map` gives its keys; over a `Set`, its values. `break` leaves the loop;
`continue` goes to the next round. A loop that runs more than 10,000,000 times stops with
`LoopLimit`, which can't be caught: a clinical program must never hang.

```pulse
List<Text> beds = ["A1", "A2", "A3"];
foreach ($beds as $bed) {
    if (bed == "A2") { continue; }
    echo bed;
}
for (int i = 0; i < 3; i++) {
    echo "round " + i;
}
var spo2 = 88 percent;
while (spo2 < 92 percent) {
    spo2 += 2 percent;
}
echo spo2;
```

```output
A1
A3
round 0
round 1
round 2
92 percent
```

## return

```text
return expression;
return expression because "reason";      (inside an agent function)
return;                                  (in a function that returns nothing)
```

A function with a return type must return on every path (`TypeError` otherwise). Inside an
agent function every `return` needs `because` (`Explainability`).

## require

```text
require condition else "message";
```

If the condition is false, the program stops with `SafetyViolation`, which can't be caught.
Inside an agent's `constraint`, a failed `require` does not stop the program; it blocks the
proposal and its message is added to `violations`. The message must not contain confidential
data.

```pulse
mg dose = 1200 mg;
echo "checking";
require dose <= 1 g else "more than 1 g in one dose";
echo "never printed";
```

```output
checking
example.pulse:3:1: runtime error [SafetyViolation] require failed: more than 1 g in one dose
      3 | require dose <= 1 g else "more than 1 g in one dose";
        | ^
```

## try, catch, finally and throw

```text
try { ... } catch (Exception e) { ... } finally { ... }
try { ... } catch (e) { ... }
throw "message";
```

`e` is the error message as `Text`. `catch` handles these errors: `Thrown` (from `throw`),
`DataError`, `KeyError`, `IndexError`, `ArithmeticError` and `ModelError`. **Safety stops
can never be caught**: `PhysiologicalLimit`, `SafetyViolation`, `SafetyCage` and `LoopLimit`
always end the run, so no program can hide a failed safety rule. Every caught error is
recorded in the audit log.

`finally` always runs: after the `try` block, after a `catch`, and also when `return`,
`break` or `continue` leaves the `try` block. `throw` takes `Text`, which must not contain
confidential data.

```pulse
function Number parse(Text t) {
    try {
        if (t.is_empty()) { throw "nothing typed"; }
        return number(t);
    } catch (Exception e) {
        echo "problem: " + e;
        return -1;
    } finally {
        echo "checked '" + t + "'";
    }
}
echo parse("16");
echo parse("");
echo parse("abc");
```

```output
checked '16'
16
problem: nothing typed
checked ''
-1
problem: 'abc' is not a number
checked 'abc'
-1
```

## echo

```text
echo expression;
```

Shows one value followed by a newline, like `print(expression)`. See
[`print` and `echo`](../api/core.md#echo).

## assert (tests)

```text
assert condition else "message";
assert throws "ErrorKind" { ... }
```

Used in `test` blocks, run by `pulse test`. A false `assert` fails the test with
`AssertionFailed`; `assert throws` passes only if that kind of error happens inside the block.
See [Declarations: tests](declarations.md#tests).
