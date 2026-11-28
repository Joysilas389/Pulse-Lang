# Dates, time and clinical codes

| Function / type | Summary |
| :--- | :--- |
| [`date`](#date) | a `Date` from `"YYYY-MM-DD"` |
| [`today`](#today) | today's date |
| [`age_years`, `age_months`, `age_days`](#age_years-age_months-and-age_days) | calendar age |
| [Date arithmetic](#date-arithmetic) | `date + 2 weeks`, `later - earlier` |
| [`now`](#now-and-wait), [`wait`](#now-and-wait) | the program's simulation clock |
| [`ICD10`, `ICD11`, `LOINC`, `SNOMED`](#clinical-codes) | checked clinical codes |

---

## date

```text
date(iso: Text) -> Date
```

A calendar date written as `YYYY-MM-DD`.

**Members** `.year`, `.month`, `.day` (each a `Number`).

**Errors**

- `TypeError` (before running): a date written in the program that does not exist, such
  as `"2026-02-31"`.
- `DataError` (catchable, while running): text built at run time that is not a date.

```pulse
Date born = date("2022-03-14");
echo born;
echo born.year;
echo born.month;
try {
    var typed = "14/03/2022";
    echo date(typed);
} catch (Exception e) {
    echo e;
}
```

```output
2022-03-14
2022
3
'14/03/2022' is not a date: write YYYY-MM-DD
```

## today

```text
today() -> Date
```

The real date of the computer, moved forward by `wait()` (below). Because it changes every day,
examples in this documentation compare with it instead of printing it.

```pulse
Date d = today();
echo d > date("2020-01-01");
```

```output
true
```

## age_years, age_months and age_days

```text
age_years(born: Date, on: Date = today()) -> Number
age_months(born: Date, on: Date = today()) -> Number
age_days(born: Date, on: Date = today()) -> Number
```

Calendar ages, as used in medicine: a child born on 14 March is one year older on each
14 March. Whole years and months are counted down, never rounded up.

**Parameters**

- `born` (*Date*): the date of birth.
- `on` (*Date*, named, optional): the date to measure the age on. Default: today.

**Errors**

- `DataError` (catchable): `born` is after `on`.

```pulse
Date born = date("2022-03-14");
Date clinic = date("2026-11-28");
echo age_years(born, on: clinic);
echo age_months(born, on: clinic);
echo age_days(date("2026-11-20"), on: clinic);
```

```output
4
56
8
```

## Date arithmetic

| Expression | Result |
| :--- | :--- |
| `d + n days` (or `weeks`) | a later `Date` |
| `d - n days` | an earlier `Date` |
| `later - earlier` | the time between, in `days` |
| `a < b`, `a == b`, ... | compare dates |

Dates move in whole days. Months and years have different lengths, so they can't be added
to a date (`ArithmeticError`); use `age_months` and `age_years` to count them.

```pulse
Date seen = date("2026-11-28");
echo seen + 2 weeks;
echo seen - 3 days;
echo date("2026-12-25") - seen;
```

```output
2026-12-12
2026-11-25
27 days
```

## now and wait

```text
now() -> hours
wait(d: Quantity of time) -> None
```

Every program has a **simulation clock** that starts at `0 hours`. `wait(d)` moves it forward
by `d` and `now()` reads it. Nothing really sleeps: this is how dose schedules and time windows
(`doses_given(c, within: 24 hours)`) are tested in a second. `today()` moves forward with it.

**Errors**

- `UnitError` (before running): `wait()` of something that is not a time (`wait(5 mg)`).

```pulse
echo now();
wait(6 hours);
wait(90 min);
echo now();
echo now().to(min);
```

```output
0 hours
7.5 hours
450 min
```

---

## Clinical codes

```text
ICD10(code: Text) -> ICD10
ICD11(code: Text) -> ICD11
LOINC(code: Text) -> LOINC
SNOMED(code: Text) -> SNOMED
```

Codes are types. A code written in the program is checked before running: ICD-10 and ICD-11
by their shape, LOINC and SNOMED CT by their check digit. Different code systems cannot be
compared or mixed by accident.

**Members**

| Member | Type | Meaning |
| :--- | :--- | :--- |
| `.code` | `Text` | the code itself |
| `.system` | `Text` | `"ICD10"`, `"ICD11"`, `"LOINC"` or `"SNOMED"` |
| `.display` | `Text` | the name, from a built-in table of common codes; empty when unknown |

**Errors**

- `CodeError` (before running): a code with the wrong shape or check digit. The message says
  what is wrong and, for an ICD-10 code written as ICD-11 (or the reverse), which one to use.
- `TypeError` (before running): comparing codes of different systems.

```pulse
ICD10 dx = ICD10("J18.9");
LOINC test = LOINC("8310-5");
echo dx.code + " (" + dx.system + "): " + dx.display;
echo test.display;
echo ICD11("2C25.0&XT8W");
```

```output
J18.9 (ICD10): Pneumonia, unspecified organism
Body temperature
2C25.0&XT8W
```

A mistyped LOINC code:

```pulse
LOINC temp = LOINC("8310-4");
```

```output
example.pulse:1:20: error [CodeError] LOINC 8310-4 has the wrong check digit (expected 8310-5): mistyped?
      1 | LOINC temp = LOINC("8310-4");
        |                    ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain CodeError
```
