# Functions

## Declaring a function

Three spellings, all equivalent:

```text
function ReturnType name(Type param, ...) { ... }        Java style
function name(Type $param, ...): ReturnType { ... }      PHP style
action name(param: Type, ...) -> ReturnType { ... }      Pulse style
```

`ReturnType name(...) { ... }` without `function` is also accepted. A function that returns
nothing has return type `void` (or none written in PHP and Pulse style). Functions are declared
at the top level and can be used anywhere in the file, including above the declaration.

```pulse
function mg doseJava(kg weight) { return weight * 15 mg/kg; }
function dosePhp(kg $weight): mg { return $weight * 15 mg/kg; }
action dosePulse(weight: kg) -> mg { return weight * 15 mg/kg }
function void announce(String bed) { echo "Bed " + bed + " ready"; }

echo doseJava(16 kg);
echo dosePhp(16 kg);
echo dosePulse(16 kg);
announce("A2");
```

```output
240 mg
240 mg
240 mg
Bed A2 ready
```

## Parameters

- **Types are required** on parameters. Arguments are converted to the parameter's unit
  (`0.016 g` for an `mg` parameter becomes `16 mg`); an argument of another kind is a
  `UnitError`.
- **Defaults**: `Type name = value`. The default is checked against the type, evaluated at each
  call, and must not be confidential. Parameters with defaults come last.
- **Named arguments**: `dose(weight: 16 kg, rate: 10 mg/kg)`, in any order, after the
  positional ones. An unknown name is a `TypeError`.

```pulse
function mg dose(kg weight, mg/kg rate = 15 mg/kg) {
    return weight * rate;
}
echo dose(16 kg);
echo dose(16000 g, 10 mg/kg);
echo dose(rate: 10 mg/kg, weight: 20 kg);
```

```output
240 mg
160 mg
200 mg
```

## Return values

- The returned value is converted to the return type's unit.
- A function with a return type must return a value on every path (`TypeError`).
- A function's result is confidential if it can carry confidential data; the checker follows
  data through every call, including recursive ones.

```pulse
function Text band(Number score) {
    if (score >= 7) { return "high"; }
    if (score >= 5) { return "medium"; }
    return "low";
}
function Number factorial(Number n) {
    return n <= 1 ? 1 : n * factorial(n - 1);
}
echo band(6);
echo factorial(5);
```

```output
medium
120
```

## api functions

```text
api function name(params): ReturnType { ... }
api function name(params): ReturnType for "Role", "Role" { ... }
```

An `api` function can be called from other programs and languages over HTTP and JSON with
`pulse serve`, or once from the command line with `pulse call`. `for "Role", ...` limits it to
signed-in staff with those roles.

- Arguments arrive as JSON and are read with the same rules as
  [`from_json`](../api/files.md#from_json): units converted, limits and missing parameters
  checked, unknown parameter names refused.
- A function whose result can carry confidential data must name roles (`PHILeak` otherwise).
- An api function can't use `form`, `confirm`, `choose` or `pick`: there is nobody to ask.
- Each call is one transaction on saved records and is recorded in the audit log with the
  signed-in user.

<!-- run: call max_daily {"weight": "16 kg"} -->
```pulse
api function max_daily(kg weight): mg {
    return min(weight * 60 mg/kg, 4 g);
}
```

```output
{
 "ok": true,
 "result": {
  "value": 960,
  "unit": "mg"
 }
}
```

The HTTP endpoints, status codes and client examples (PHP, Java, JavaScript) are in
[Command line: pulse serve](../cli.md) and the tutorial
[21. Web and other languages](../guide/21-web.md).

## Methods

Functions declared inside a class are methods; see [Classes](classes.md#methods). Functions
declared inside an agent return proposals; see [Agents](agents.md).
