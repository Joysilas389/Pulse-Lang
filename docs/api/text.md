# Text

Members of the `Text` type (also spelled `String`). Text is immutable: every method returns a
new value and leaves the original unchanged. Positions count from 0.

Text literals, interpolation (`"Dose {dose}"`) and joining with `+` are described in
[Lexical structure](../reference/lexical.md) and
[Expressions and operators](../reference/expressions.md).

| Member | Returns | Summary |
| :--- | :--- | :--- |
| [`.length`](#length) | `Number` | number of characters |
| [`.upper()`, `.lower()`](#upper-and-lower) | `Text` | change case |
| [`.trim()`](#trim) | `Text` | remove spaces at both ends |
| [`.contains(t)`](#contains) | `Bool` | whether `t` occurs |
| [`.starts_with(t)`, `.ends_with(t)`](#starts_with-and-ends_with) | `Bool` | test the beginning or end |
| [`.index_of(t)`](#index_of) | `Number` | first position of `t`, or -1 |
| [`.replace(old, new)`](#replace) | `Text` | replace every occurrence |
| [`.split(sep)`](#split) | `List<Text>` | cut into pieces |
| [`.substring(a[, b])`](#substring) | `Text` | a part of the text |
| [`.is_empty()`](#is_empty) | `Bool` | whether the text has no characters |
| [`.matches(p)`](#matches) | `Bool` | whether the whole text fits a pattern |
| [`.find_all(p)`](#find_all) | `List<Text>` | every part that fits a pattern |
| [`.replace_all(p, r)`](#replace_all) | `Text` | replace every part that fits a pattern |

**Java and PHP spellings.** `startsWith`, `endsWith`, `indexOf`, `isEmpty`, `toUpperCase`,
`toLowerCase`, `toUpper`, `toLower`, `replaceAll` and `findAll` are accepted as other names
for the same methods.

**Privacy.** The result of any method on confidential text is itself confidential.

---

## length

```text
t.length -> Number
```

The number of characters. A property, so it has no brackets.

```pulse
echo "paracetamol".length;
echo "".length;
```

```output
11
0
```

## upper and lower

```text
t.upper() -> Text
t.lower() -> Text
```

The text in capitals or in small letters. Use `lower()` to compare answers without caring
about case.

```pulse
echo "Ward 3".upper();
echo "YES".lower() == "yes";
```

```output
WARD 3
true
```

## trim

```text
t.trim() -> Text
```

The text without spaces, tabs and newlines at the beginning and end.

```pulse
var typed = "   16 kg  ";
echo "[" + typed.trim() + "]";
```

```output
[16 kg]
```

## contains

```text
t.contains(part: Text) -> Bool
```

Whether `part` occurs anywhere in the text. Case matters.

```pulse
var note = "fever, cough, no rash";
echo note.contains("cough");
echo note.contains("Cough");
```

```output
true
false
```

## starts_with and ends_with

```text
t.starts_with(prefix: Text) -> Bool
t.ends_with(suffix: Text) -> Bool
```

```pulse
var code = "J18.9";
echo code.starts_with("J");
echo "report.csv".ends_with(".csv");
```

```output
true
true
```

## index_of

```text
t.index_of(part: Text) -> Number
```

The position of the first occurrence of `part`, counting from 0, or `-1` when it does not
occur.

```pulse
var bp = "120/80";
echo bp.index_of("/");
echo bp.index_of("-");
```

```output
3
-1
```

## replace

```text
t.replace(old: Text, new: Text) -> Text
```

Replaces every occurrence of `old` with `new`. For patterns, use
[`replace_all`](#replace_all).

```pulse
echo "37,8".replace(",", ".");
echo "a-b-c".replace("-", " ");
```

```output
37.8
a b c
```

## split

```text
t.split(separator: Text) -> List<Text>
```

Cuts the text at every `separator`. Pieces may be empty.

**Errors**

- `ArithmeticError` (catchable): `separator` is empty.

```pulse
var parts = "120/80".split("/");
echo parts;
echo number(parts[0]) - number(parts[1]);
echo "a,,b".split(",");
```

```output
[120, 80]
40
[a, , b]
```

## substring

```text
t.substring(start: Number) -> Text
t.substring(start: Number, end: Number) -> Text
```

The characters from position `start` up to, but not including, `end`. Without `end`, the
rest of the text.

**Errors**

- `IndexError` (catchable): a position is outside the text, or `end < start`.

```pulse
var mrn = "KBTH-004512";
echo mrn.substring(0, 4);
echo mrn.substring(5);
try {
    echo mrn.substring(3, 99);
} catch (Exception e) {
    echo e;
}
```

```output
KBTH
004512
index 99 out of range for length 11
```

## is_empty

```text
t.is_empty() -> Bool
```

Whether the text has no characters. `" "` is not empty: trim it first.

```pulse
echo "".is_empty();
echo " ".trim().is_empty();
```

```output
true
true
```

## Patterns

`matches`, `find_all` and `replace_all` use regular expressions (the same syntax as Python's
`re` module). A pattern written as a literal is checked before the program runs, so a broken
pattern is a `RegexError` instead of a crash. A pattern built at run time that is invalid stops
with a catchable `DataError`. Single-quoted text (`'\d+'`) is convenient for patterns because
`{` and `\` are not special in it.

## matches

```text
t.matches(pattern: Text) -> Bool
```

Whether the **whole** text fits the pattern (not just a part of it).

```pulse
echo "J18.9".matches('[A-Z][0-9]{2}(\.[0-9])?');
echo "code J18.9".matches('[A-Z][0-9]{2}(\.[0-9])?');
```

```output
true
false
```

## find_all

```text
t.find_all(pattern: Text) -> List<Text>
```

Every part of the text that fits the pattern, from left to right.

```pulse
var note = "BP 120/80 at 08:00, 135/90 at 14:00";
echo note.find_all('[0-9]+/[0-9]+');
```

```output
[120/80, 135/90]
```

## replace_all

```text
t.replace_all(pattern: Text, replacement: Text) -> Text
```

Replaces every part that fits the pattern. In `replacement`, `$1`, `$2`, ... insert the
pattern's groups.

```pulse
echo "2026-03-14".replace_all('([0-9]+)-([0-9]+)-([0-9]+)', '$3/$2/$1');
echo "too   many    spaces".replace_all(' +', ' ');
```

```output
14/03/2026
too many spaces
```
