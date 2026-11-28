# 1. Your first program

## Printing

A program is a list of instructions. The computer follows them one by one, from the top
of the file to the bottom. The simplest instruction is `echo`, which shows something on
the screen:

```pulse
echo "Ward round starting";
echo "Bed A1: review";
echo "Bed A2: discharge";
```

```output
Ward round starting
Bed A1: review
Bed A2: discharge
```

Text goes between double quotes `"..."`. Each instruction ends with a semicolon `;`, as in
PHP and Java. In Pulse the semicolon is optional, so you can leave it out if you prefer.

`print(...)` does the same as `echo`. It can show several values at once, separated by
spaces:

```pulse
print("Temperature", 38.6, "degrees")
print(3 + 4)
echo 120 / 4;
```

```output
Temperature 38.6 degrees
7
30
```

Numbers don't need quotes. Pulse works out `3 + 4` and `120 / 4` before printing them.

## Comments

A comment is a note for people. Pulse ignores it. Use comments to explain *why* the
program does something.

```pulse
// A comment starts with two slashes and runs to the end of the line.
echo "Start of shift";   // a comment can follow an instruction

/* A block comment can
   cover several lines. */
echo "End of shift";
```

```output
Start of shift
End of shift
```

## Pulse checks everything first

This is the most important idea in Pulse. Before running anything, Pulse reads the whole
file and checks it. If it finds a mistake anywhere, even on the last line, it runs
**nothing**:

```pulse
echo "Giving the first dose";
echo "Giving the second dose"
ech "Recording the doses";
```

```output
example.pulse:3:1: error [NameError] 'ech' is not defined
      3 | ech "Recording the doses";
        | ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain NameError
```

Notice that the first line was **not** printed, even though it was correct. In medicine
that matters: you don't want a program to give the first dose and then crash before it
records it.

Read an error message like this:

- `example.pulse:3:1` means file `example.pulse`, line 3, column 1.
- `[NameError]` is the kind of error: Pulse doesn't know the name `ech`.
  `pulse explain NameError` tells you more.
- The line is shown with a `^` under the place where Pulse got confused.

Fix `ech` to `echo` and the program runs.

## Upper and lower case

Pulse cares about upper and lower case. `echo` works, `Echo` and `ECHO` don't. Names you
make yourself follow the same rule: `dose` and `Dose` are two different names.

## Try it

1. Write a program that prints your name and your ward on two lines.
2. Add a comment above each line explaining it.
3. Make a deliberate spelling mistake and read the error. Then fix it.

Next: [2. Variables and constants](02-variables.md)
