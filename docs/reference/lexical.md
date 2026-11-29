# Lexical structure

How the text of a Pulse program is read: characters, comments, names, numbers and text
literals. Source files are UTF-8 and use the extension `.pulse`.

## Program structure

A program is a sequence of **declarations** (`class`, `agent`, `function`/`action`, `type`,
`enum`, `const`, `protocol`, `department`, `on`, `test`, `import`) and **statements**, in any
order. Declarations are visible everywhere in the file, including above where they are
written. Statements run from top to bottom.

Pulse runs a program in two phases:

1. **Verification.** The whole program is parsed and checked: types, units, privacy and the
   AI safety cage. If any error is found, **nothing runs**.
2. **Execution.** The verified program runs from top to bottom.

```pulse
echo dose(16 kg);                       // a statement can use a function declared below

function mg dose(kg weight) {
    return weight * 15 mg/kg;
}
```

```output
240 mg
```

## Comments

| Form | Meaning |
| :--- | :--- |
| `// text` | to the end of the line |
| `/* text */` | a block, possibly over several lines |
| `/// text` or `/** text */` | a doc comment for the declaration that follows (read by `pulse doc`) |

## Statements and semicolons

A semicolon at the end of a statement is optional. Line breaks separate statements, with one
rule: a `(` or `[` at the start of a line begins a new expression; it does not call or index
the previous line.

```pulse
var a = 1
var b = 2;
echo a + b
```

```output
3
```

## Identifiers

A letter or `_`, then letters, digits or `_`. Names are case-sensitive: `dose` and `Dose` are
different. A `$` before a name is allowed and ignored (PHP style), so `$dose` is `dose`.

By convention, variables and functions are `lower_case` or `camelCase`, and classes, agents,
enums and departments are `PascalCase`.

A unit name (`h`, `min`, `mg`, ...) used as a variable is allowed, but a quantity such as
`500 mL / h` is then ambiguous and refused (`NameError`); rename the variable.

## Keywords

These words are reserved everywhere and can't be used as names:

```text
action agent and because break catch class confidential constraint continue else elseif
false finally for foreach function if import in inherits let limit none not null object
or require return review self this throw true try type var while
```

Other words have a meaning only where they appear, and are otherwise ordinary names:
`new`, `switch`, `case`, `default`, `const`, `enum`, `protocol`, `interface`, `follows`,
`implements`, `extends`, `private`, `protected`, `public`, `super`, `parent`, `api`,
`department`, `staff`, `agents`, `on`, `when`, `emit`, `test`, `assert`, `throws`, `signoff`,
`by`, `fhir`, `as`, `fn`, `echo`, and, since 2.7, `match`, `requires`, `ensures`, `invariant`,
`result`, `machine`, `states`, `final`, `event`, `enter`, `unit`, `retry`, `times`, `every`,
`backoff`, and the type names (`int`, `String`, `List`, ...). Using them as names works but
makes code harder to read.

Symbols added in 2.7: `..<` (a range without its top, in `match`) and `|>` (the pipeline).
Using a reserved word as a name is a `SyntaxError`.

## Numbers

`42`, `0.5`, `-3`. A leading digit is required (`0.5`, not `.5`). There is no scientific
notation; write `0.00000004`. All numbers are decimal floating point; `int` is another name
for `Number` (see [Types](types.md)).

## Quantities

A number followed by a unit **on the same line** is a quantity: `16 kg`, `15 mg/kg`,
`125 mL/hours`, `22 kg/m^2`. Units combine with `*`, `/` and `^n`. See
[Types and units](types.md#units).

## Text literals

| Form | Interpolation | Escapes | Lines |
| :--- | :--- | :--- | :--- |
| `"double quoted"` | yes: `{expression}` | `\n \t \r \" \\` | one |
| `'single quoted'` | no | none (backslash is a plain character) | may span lines |

In double-quoted text, `{expression}` inserts a value as `print` would show it. Write `{{`
and `}}` for literal braces. Inside a pattern, `{6}` and `{2,4}` are repeat counts, not
interpolation. Single-quoted text is convenient for JSON, regular expressions and HL7.

```pulse
var weight = 16 kg;
echo "Dose: {weight * 15 mg/kg} for {weight}";
echo "Braces: {{like this}}";
echo 'No {interpolation} here, and \d stays';
echo "Tab:\tafter";
```

```output
Dose: 240 mg for 16 kg
Braces: {like this}
No {interpolation} here, and \d stays
Tab:	after
```

Text built from confidential data is itself confidential: see [Privacy rules](privacy.md).

## Booleans and none

`true` and `false`. `none` (also `null`) is only the result of a function that returns
nothing; it can't be stored in a variable, so there is no null value to forget to check.
