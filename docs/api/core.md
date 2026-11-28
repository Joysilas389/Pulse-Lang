# Output and conversion

Functions that show values, turn values into text and back, and write log lines.

| Function | Summary |
| :--- | :--- |
| [`print`](#print) / [`echo`](#echo) | show values on the screen |
| [`text`](#text) | any value as `Text` |
| [`number`](#number) | read a number (with or without a unit) from `Text` |
| [`is_number`](#is_number) | whether `Text` holds a plain number |
| [`format`](#format) | a number as `Text` with a fixed number of decimals |
| [`log`](#log) | a clinical log line, kept in the audit log |

All of them are **output sinks** or **conversions** for privacy purposes: confidential data
can never reach `print`, `echo` or `log` (a `PHILeak` before the program runs), and `text()`
of confidential data is itself confidential. See [Privacy and audit](privacy.md).

---

## print

```text
print(value, ...) -> None
```

Shows each value on one line, separated by single spaces, followed by a newline.

**Parameters**

- `value` (*any*): one or more values. Quantities print with their unit (`240 mg`),
  booleans as `true`/`false`, lists as `[a, b]`, objects as `Class(field: value, ...)`.

**Returns** nothing.

**Errors**

- `PHILeak` (before running): a value is confidential, or the call sits inside an `if`
  whose condition depends on confidential data.
- `TypeError` (before running): printing `None`.

**Example**

```pulse
print("Weight:", 16 kg, "Fever:", true);
print([1, 2, 3]);
```

```output
Weight: 16 kg Fever: true
[1, 2, 3]
```

## echo

```text
echo expression;
```

A statement, not a function (PHP style). It shows one value followed by a newline and follows
the same privacy rules as `print`.

**Example**

```pulse
var dose = 16 kg * 15 mg/kg;
echo "Dose: " + dose;
echo dose;
```

```output
Dose: 240 mg
240 mg
```

## text

```text
text(value) -> Text
```

Converts any value to the text that `print` would show.

**Parameters**

- `value` (*any*): the value to convert.

**Returns** `Text`. The result is confidential if `value` is.

**Example**

```pulse
Text t = text(37.8 degC);
echo t.length;
echo "[" + text(42) + "]";
```

```output
9
[42]
```

## number

```text
number(t: Text) -> Number
```

Reads a plain number from text, such as a value a person typed. To give it a unit, multiply:
`number(t) * 1 kg`.

**Parameters**

- `t` (*Text*): the text, such as `"16.5"`. Spaces around it are ignored.

**Returns** `Number`.

**Errors**

- `DataError` (catchable): the text is not a plain number (`"sixteen"`, `"70 kg"`).

**Example**

```pulse
echo number("16.5") * 2;
echo number("70") * 1 kg;
try {
    echo number("sixteen");
} catch (Exception e) {
    echo "not a number: " + e;
}
```

```output
33
70 kg
not a number: 'sixteen' is not a number
```

## is_number

```text
is_number(t: Text) -> Bool
```

Whether the text is a plain decimal number such as `"16"`, `"-2.5"` or `" 3 "`. Units and
exponents are not accepted. Use it before `number()` to avoid a `DataError`.

**Example**

```pulse
echo is_number("16.5");
echo is_number("16.5 kg");
echo is_number("abc");
```

```output
true
false
false
```

## format

```text
format(x: Number | Quantity, decimals: Number) -> Text
```

Writes a number with exactly `decimals` digits after the point, rounding half up
(`2.25` to one decimal is `2.3`). The unit is kept. Without `decimals:` it gives the same
text as `text(x)`.

**Parameters**

- `x` (*Number or quantity*): the value.
- `decimals` (*Number*, named, optional): a whole number from 0 to 10.

**Returns** `Text`.

**Errors**

- `DataError` (catchable): `decimals` is not a whole number from 0 to 10.

**Example**

```pulse
echo format(2.25, decimals: 1);
echo format(16 kg * 15.333 mg/kg, decimals: 0);
echo format(5, decimals: 2);
```

```output
2.3
245 mg
5.00
```

## log

```text
log(message: Text, level: Text = "info") -> None
```

Writes a line to the clinical log. The line is shown on the error stream as
`[LEVEL] message` and kept in the audit log, so it is part of the permanent record.

**Parameters**

- `message` (*Text*): what happened. It must not contain confidential data.
- `level` (*Text*, named, optional): `"debug"`, `"info"`, `"warning"` or `"error"`.

**Returns** nothing.

**Errors**

- `PHILeak` (before running): the message contains confidential data.

**Example**

```pulse
log("ward round started", level: "info");
log("bed A2 observations overdue", level: "warning");
echo "done";
```

```output
[INFO] ward round started
[WARNING] bed A2 observations overdue
done
```
