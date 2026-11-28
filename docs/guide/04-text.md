# 4. Text

Text (called a *string* in most languages) is any sequence of letters, digits and
symbols: a name, a note, a diagnosis. Its type is `Text`, and `String` means the same.

## Writing text

Put text in double quotes. Inside double quotes, `{...}` inserts a value:

```pulse
String ward = "Paediatrics";
int beds = 12;
echo "{ward} has {beds} beds, {beds - 3} are free.";
```

```output
Paediatrics has 12 beds, 9 are free.
```

Any expression can go inside the braces, such as a sum or a function call, except one
that contains quotes. For that, put the value in a variable first.

**Single quotes** make plain text: braces are just braces. This is handy for text that
contains `{` or `%`, and single-quoted text can run over several lines (as in PHP):

```pulse
echo 'Use {name} as a placeholder';
String msg = 'MSH|^~\&|LAB|KBTH
PID|1||KBTH-001234';
echo msg;
```

```output
Use {name} as a placeholder
MSH|^~\&|LAB|KBTH
PID|1||KBTH-001234
```

Special characters in double quotes start with a backslash: `\n` a new line, `\t` a tab,
`\"` a double quote, `\\` a backslash, `\{` a brace.

```pulse
echo "Line one\nLine two";
echo "She said \"no pain\"";
echo "Use \{braces\} literally";
```

```output
Line one
Line two
She said "no pain"
Use {braces} literally
```

## Joining text

`+` joins text with text, or with any other value, as in Java:

```pulse
var temp = 38.9 degC;
echo "Temperature: " + temp;
echo "Fever: " + (temp >= 38 degC);
echo "Beds: " + 12;
```

```output
Temperature: 38.9 degC
Fever: true
Beds: 12
```

## Text methods

A **method** is something a value can do. Write the value, a dot, and the method name.
Text has many:

```pulse
String note = "  Pt has Fever, no cough  ";
String clean = note.trim();

echo clean;
echo clean.lower();
echo clean.upper();
echo clean.length;
echo clean.contains("Fever");
echo clean.starts_with("Pt");
echo clean.ends_with("cough");
echo clean.index_of("no");
echo clean.replace("Pt", "Patient");
echo clean.substring(0, 6);
echo "".is_empty();
```

```output
Pt has Fever, no cough
pt has fever, no cough
PT HAS FEVER, NO COUGH
22
true
true
true
14
Patient has Fever, no cough
Pt has
true
```

Positions start at **0**, not 1: the first letter is at position 0. `substring(0, 6)`
takes positions 0 to 5. `index_of` gives `-1` when the text isn't there. `.length` has no
brackets because it is a property, not an action.

Methods can be chained: `note.trim().lower()` trims, then lowers.

Text can be compared with `==` and `!=`, and also with `<`, `<=`, `>` and `>=`, which
compare alphabetically (capitals before small letters, as in a dictionary of codes):

```pulse
echo "J18" < "K00";
echo "apple" > "banana";
```

```output
true
false
```

Java spellings also work: `toUpperCase()`, `toLowerCase()`, `startsWith()`,
`endsWith()`, `indexOf()`, `isEmpty()`.

## Splitting and joining lists

```pulse
String vitals = "T 38.9, HR 140, RR 32";
List<Text> parts = vitals.split(", ");
echo parts;
echo parts[1];
echo parts.join(" | ");
```

```output
[T 38.9, HR 140, RR 32]
HR 140
T 38.9 | HR 140 | RR 32
```

Lists are explained in chapter 8.

## Text to numbers and back

Text typed by a person or read from a file is still text, even when it looks like a
number. Turn it into a number with `number(...)`, and check first with `is_number(...)`:

```pulse
String typed = "16.5";
if (is_number(typed)) {
    var weight = number(typed) * 1 kg;
    echo "Weight: {weight}";
}
echo text(240 mg);
echo text(240 mg).length;
```

```output
Weight: 16.5 kg
240 mg
6
```

Multiplying a plain number by `1 kg` gives it a unit. `text(...)` turns any value into
text.

## Formatting numbers

`format(value, decimals: n)` shows a number with exactly `n` decimal places:

```pulse
var dose = 16.35 kg * 15 mg/kg;
echo format(dose, decimals: 1);
echo format(dose, decimals: 0);
echo format(2.5, decimals: 2);
```

```output
245.3 mg
245 mg
2.50
```

## Patterns (regular expressions)

A **pattern** describes the shape of text, such as "a letter then one or two digits".
Patterns are useful for checking codes and pulling numbers out of notes.

```pulse
String bed = "B12";
echo bed.matches("[A-D][0-9]{1,2}");      // the whole text must fit the pattern

String note = "Gave 240 mg at 08:00 and 240 mg at 14:00";
echo note.find_all("[0-9]+ mg");          // every part that fits

String phone = "Mother on 0244123456, call after 5";
echo phone.replace_all("0[0-9]{9}", "[phone]");

echo "2026-11-28".replace_all("([0-9]{4})-([0-9]{2})-([0-9]{2})", "$3/$2/$1");
```

```output
true
[240 mg, 240 mg]
Mother on [phone], call after 5
28/11/2026
```

The pattern language in a nutshell:

| Pattern | Means |
| :--- | :--- |
| `[A-D]` | one letter from A to D |
| `[0-9]` or `\d` | one digit |
| `+` | one or more of the thing before |
| `*` | zero or more |
| `?` | optional |
| `{2}`, `{1,3}` | exactly 2, or 1 to 3 |
| `.` | any character |
| `(...)` | a group; `$1`, `$2` refer to groups in `replace_all` |
| `a\|b` | a or b |

A pattern written in the program is checked before it runs, so a broken pattern is a
`RegexError`, not a crash halfway through a ward round:

```pulse
echo "A12".matches("[A-D");
```

```output
example.pulse:1:20: error [RegexError] '[A-D' is not a valid pattern: unterminated character set
      1 | echo "A12".matches("[A-D");
        |                    ^
        = hint: escape special characters with a backslash, e.g. \. for a dot

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain RegexError
```

## Try it

1. Make a note `"  Child, 4 yrs, T 39.1, no rash  "`, trim it and print it in capitals.
2. Check whether it mentions `"rash"`.
3. Use `find_all` to pull out the temperature `39.1`.

Next: [5. Making decisions](05-decisions.md)
