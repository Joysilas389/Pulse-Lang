# 29. Reliable code: `retry` and pipelines

This chapter covers two tools for code that talks to the outside world and handles data: a
`retry` block for services that sometimes fail, and the pipeline operator `|>` for writing
data steps in the order they happen.

## Why retry?

Laboratory systems, pharmacy servers and web services fail now and then for a moment: a
network blip, a busy server, a restart. Giving up at the first failure makes a program
fragile; retrying in a loop by hand is easy to get wrong (no pause, so the server is
hammered; no limit, so the loop never ends; the last error lost). `retry` does it properly
in one line.

To show it without a real server, these examples use a small class that fails the first few
times it is asked, like a busy service:

```pulse
class LabSystem {
    Number fails_first;          // how many calls fail before it answers
    Number calls = 0;

    function Text potassium() {
        this.calls += 1;
        if (this.calls <= this.fails_first) {
            throw "lab system busy";
        }
        return "K+ 4.1 mmol/L";
    }
}

var lab = new LabSystem(fails_first: 2);
retry 5 times {
    echo lab.potassium();
}
echo "calls made: " + lab.calls;
```

```output
K+ 4.1 mmol/L
calls made: 3
```

`retry N times { ... }` runs the block. If an error that `try` could catch happens
(`Thrown`, `DataError` from a file or web request, `ModelError` from an AI call, ...), it
runs the block again, up to N attempts in total. As soon as one attempt gets through the
whole block, it stops.

## Waiting between attempts, and backing off

Retrying at once rarely helps a busy server. `every` waits between attempts, and `backoff`
multiplies the wait each time (*exponential backoff*, the standard way to be kind to a
struggling service):

```pulse
class LabSystem {
    Number fails_first;
    Number calls = 0;

    function Text potassium() {
        this.calls += 1;
        if (this.calls <= this.fails_first) {
            throw "lab system busy";
        }
        return "K+ 4.1 mmol/L";
    }
}

var lab = new LabSystem(fails_first: 3);
retry 5 times every 2 s backoff 2 {
    echo lab.potassium();
}
echo "calls: " + lab.calls + ", time waited: " + now().to(s);
```

```output
K+ 4.1 mmol/L
calls: 4, time waited: 14 s
```

The waits were 2 s, 4 s and 8 s. Waiting uses Pulse's clock (chapter 12): in a real run it
is real time, and in tests and the Argon simulator time is simulated, so a test with retries
runs instantly and gives the same answer every time.

## When every attempt fails

If the last attempt fails too, its error carries on as if there were no `retry`, so nothing
is silently swallowed:

```pulse
function Text fetch_potassium() {
    throw "lab system down";
}

retry 3 times every 1 s {
    echo fetch_potassium();
}
echo "not reached";
```

```output
example.pulse:2:5: runtime error [Thrown] lab system down
      2 |     throw "lab system down";
        |     ^
```

Or give a fallback with `else`. It runs only when every attempt has failed, and can name the
last error, like `catch`:

```pulse
function Text fetch_potassium() {
    throw "lab system down";
}

var result = "";
retry 3 times every 1 s {
    result = fetch_potassium();
} else (e) {
    result = "unavailable (" + e + "): repeat the sample on the ward analyser";
}
echo result;
```

```output
unavailable (lab system down): repeat the sample on the ward analyser
```

## Safety stops are never retried

A `retry` only repeats errors that `try` can catch. Safety stops, such as a value outside a
`limit`, a failed `require`, a broken contract or a missing sign-off, stop the program at
once, however many attempts are left. A dose that is unsafe is not made safe by trying again:

```pulse
class Infusion {
    mL/hours rate limit 0 mL/hours .. 500 mL/hours;
}

var asked = 600 mL/hours;      // a typing slip: 600 instead of 60
var attempts = 0;
retry 3 times {
    attempts += 1;
    echo "attempt " + attempts;
    var pump = new Infusion(rate: asked);
    echo "set " + pump.rate;
}
```

```output
attempt 1
example.pulse:10:35: runtime error [PhysiologicalLimit] Infusion.rate = 600 mL/hours is outside the allowed range 0 mL/hours .. 500 mL/hours
     10 |     var pump = new Infusion(rate: asked);
        |                                   ^
```

## Rules for retry

- The number of times is a whole number, at least 1. It may be a variable: then it is checked
  when the retry starts, and 0 or 2.5 stops the program with a `TypeError`.
- `every` takes a time (`every 30 s`, `every 2 min`); `backoff` takes a plain number and
  can only follow `every`.
- `break` and `continue` can't jump out of a retry block (a loop inside it can still use
  them). Set a variable and test it after the block instead.
- `return` inside a retry block returns from the function, as usual.
- Every caught attempt is recorded in the audit log (`error_caught`), and every wait too.

## Pipelines: `|>`

Data handling is a series of steps: take the readings, keep the valid ones, convert them,
add them up, round. Written as nested calls, the steps read inside out:

```pulse
var outputs = [45 mL, 60 mL, 0 mL, 55 mL, 70 mL];
echo round(sum(outputs.filter(v -> v > 0 mL)), 0);
```

```output
230 mL
```

The pipeline operator `|>` passes the value on its left into the call on its right, so the
steps read left to right, in the order they happen:

```pulse
var outputs = [45 mL, 60 mL, 0 mL, 55 mL, 70 mL];
var total = outputs
    |> .filter(v -> v > 0 mL)
    |> sum
    |> round(0);
echo total;
```

```output
230 mL
```

The three forms:

| Write | Means |
| :--- | :--- |
| `x \|> f` | `f(x)` |
| `x \|> f(a, b)` | `f(x, a, b)`: `x` becomes the first argument |
| `x \|> .m(a)` | `x.m(a)`: call a method of `x` |

`|>` works with built-in functions, your own functions and methods, and every result is
type- and unit-checked as usual. It binds more loosely than everything except `? :`, so
`a + b |> f` means `f(a + b)`.

## A pipeline with your own functions

```pulse
function List<degC> plausible(List<degC> temps) {
    return temps.filter(t -> t >= 30 degC && t <= 44 degC);
}

function degC highest(List<degC> temps) {
    var top = temps[0];
    for (degC t : temps) {
        top = max(top, t);
    }
    return top;
}

var raw = [37.2 degC, 38.9 degC, 3.9 degC, 38.1 degC, 99 degC];
var peak = raw |> plausible |> highest;
echo "peak temperature: {peak}";

var report = "  Fever,   SETTLING  " |> .trim() |> .lower() |> .replace(",   ", ", ");
echo report;
```

```output
peak temperature: 38.9 degC
fever, settling
```

The thermometer misreads (3.9 °C, 99 °C) are filtered out before the peak is taken, and the
code says so in the order it happens.

## Summary

- `retry N times [every T [backoff F]] { ... } [else (e) { ... }]` repeats a block after
  catchable errors, waiting between attempts; safety stops are never retried.
- When every attempt fails, the last error carries on, or the `else` block handles it.
- `x |> f(args)` is `f(x, args)`, and `x |> .m()` is `x.m()`: data steps read left to right.

Next: [30. Putting it together: an early-warning system](30-worked-example.md)
