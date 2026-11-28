# 10. Errors

Every programmer makes mistakes all day long. Pulse's job is to catch them as early as
possible and explain them clearly. This chapter shows the three kinds of error, how to
read them, and how a program can handle problems in its data.

## Three kinds of error

| Kind | When it's found | Example | What runs |
| :--- | :--- | :--- | :--- |
| **Verification error** | before running | `16 kg + 5 mL` | nothing |
| **Runtime error** | while running | a weight from a file is 500 kg | everything up to that line |
| **Warning** | before running | a variable you never use | everything: it's advice |

Pulse finds most mistakes before running, so they never touch a patient. Runtime errors
come from **data**: a file, a form, a database or an AI model gave a value the program
can't accept.

## Reading an error

```pulse
var weight = 16 kg;
var dose = weight * 15 mg/kg;
var volume = dose + 5 mL;
```

```output
example.pulse:3:19: error [UnitError] cannot add mg [mass] and mL [volume]
      3 | var volume = dose + 5 mL;
        |                   ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain UnitError
```

1. **Where:** `example.pulse:3:19` means line 3, column 19.
2. **What kind:** `[UnitError]`.
3. **What happened:** the message in plain words.
4. **The line**, with `^` under the exact spot.
5. Sometimes a `hint` saying how to fix it.

When there are several errors, Pulse lists them all, so you can fix them in one go.
Start with the first one: a later error is sometimes caused by an earlier one.

`pulse explain` gives a longer explanation of any kind of error, with an example of the
fix:

```sh
pulse explain UnitError
```

Chapter 23 lists every kind of error.

## "Did you mean ...?"

When you misspell a name, Pulse suggests the closest one it knows:

```pulse
var temperature = 38.4 degC;
echo temprature;
```

```output
example.pulse:2:6: error [NameError] 'temprature' is not defined
      2 | echo temprature;
        |      ^
        = hint: did you mean 'temperature'?

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NameError
```

## Warnings

A warning doesn't stop the program, but it usually points to a real mistake. Here the
dose is worked out and then thrown away, because it was never stored or printed:

```pulse
var weight = 16 kg;
weight * 15 mg/kg;
echo "done";
```

```output
example.pulse:2:1: warning [Unused] expression result is not used
      2 | weight * 15 mg/kg;
        | ^
done
```

The program still ran (`done` was printed after the warning), but the warning shows the
line that was probably meant to be `var dose = weight * 15 mg/kg;`.

## Handling problems in data: try and catch

Some problems can't be known in advance, such as a file that is missing. `try` runs some
code, and if a problem happens inside it, `catch` runs instead of the program stopping.
`finally` always runs at the end, whatever happened:

```pulse
try {
    String text = read_text("ward_list.txt");
    echo text;
} catch (Exception e) {
    echo "Could not read the ward list: " + e;
} finally {
    echo "Ward round continues";
}
```

```output
Could not read the ward list: cannot read ward_list.txt: No such file or directory
Ward round continues
```

`e` holds the message as text. `catch (e)` (without a type) also works.

`throw` raises your own problem, which a `catch` further up can handle:

```pulse
function kg parseWeight(String typed) {
    if (!is_number(typed)) {
        throw "'{typed}' is not a weight";
    }
    return number(typed) * 1 kg;
}

foreach (["16.5", "sixteen", "21"] as $t) {
    try {
        echo parseWeight(t);
    } catch (e) {
        echo "Skipped: " + e;
    }
}
```

```output
16.5 kg
Skipped: 'sixteen' is not a weight
21 kg
```

A `throw` that nobody catches stops the program with a `Thrown` error.

## Safety stops can't be caught

Some runtime errors mean that continuing would be unsafe:

- `PhysiologicalLimit`: an impossible value, such as a 160 kg child.
- `SafetyViolation`: a `require` failed.
- `SafetyCage`: an AI proposal was misused, such as given without sign-off.
- `LoopLimit`: a loop ran away.

These go straight through any `catch`. A program can never hide a failed safety rule by
catching it:

```pulse
class Child {
    String name;
    kg weight limit 0.3 kg .. 150 kg;
}
var c = new Child(name: "Ama", weight: 16 kg);
try {
    c.weight = c.weight * 10;
} catch (e) {
    echo "ignored";      // never runs
}
echo "never printed";
```

```output
example.pulse:7:5: runtime error [PhysiologicalLimit] Child.weight = 160 kg is outside the allowed range 0.3 kg .. 150 kg
      7 |     c.weight = c.weight * 10;
        |     ^
```

The errors you *can* catch are about data: `Thrown`, `DataError` (bad file or form
data), `KeyError` (missing map key), `IndexError` (list position out of range),
`ArithmeticError` (such as dividing by zero) and `ModelError` (the AI gave an unusable
answer). Every caught error is also written to the audit log.

## Exit codes

When Pulse finishes it tells the system how it went, which matters when another program
runs Pulse:

| Code | Means |
| :--- | :--- |
| 0 | finished normally |
| 1 | verification failed: nothing ran |
| 2 | a runtime error stopped it |

## Try it

1. Write a program with three different mistakes and read all three errors.
2. Use `try` and `catch` to read a file that doesn't exist.
3. Write a function that `throw`s when a temperature is below 30 degC, and catch it.

Next: [11. Patient privacy](11-privacy.md)
