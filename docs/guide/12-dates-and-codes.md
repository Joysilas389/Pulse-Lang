# 12. Dates and clinical codes

## Dates

A `Date` is a calendar day. Make one from text in the international format
year-month-day:

```pulse
Date born = date("2022-03-14");
echo born;
echo born.year;
echo born.month;
echo born.day;
```

```output
2022-03-14
2022
3
14
```

A date written in the program is checked before running, so a 31st of February is
caught at once:

```pulse
Date d = date("2026-02-31");
```

```output
example.pulse:1:15: error [TypeError] '2026-02-31' is not a date: there is no such day in the calendar
      1 | Date d = date("2026-02-31");
        |               ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain TypeError
```

### Ages

Ages in medicine are calendar ages: a child born on 14 March is one year older on each
14 March. `age_years`, `age_months` and `age_days` work this out properly, either for
today or `on:` a given date:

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

Without `on:` they use today's date: `age_years(born)`.

### Date arithmetic

Add or subtract days, weeks, months or years to get another date. Subtract two dates to
get the time between them:

```pulse
Date seen = date("2026-11-28");
Date followUp = seen + 2 weeks;
Date started = seen - 3 days;

echo followUp;
echo started;
echo followUp - seen;
echo followUp > seen;
```

```output
2026-12-12
2026-11-25
14 days
true
```

`today()` is the real date. Pulse programs also have a **simulation clock** that starts at
0 hours: `wait(6 hours)` moves it forward and `now()` reads it. Nothing really sleeps;
it's how dose schedules are tested without waiting six hours (chapter 15):

```pulse
echo now();
wait(6 hours);
echo now();
wait(90 min);
echo now();
```

```output
0 hours
6 hours
7.5 hours
```

## Clinical codes

Hospitals describe diagnoses, tests and findings with standard codes. Pulse knows four
code systems as types:

| Type | System | Used for | Example |
| :--- | :--- | :--- | :--- |
| `ICD11` | ICD-11 (WHO, current since 2022) | diagnoses, death certificates, statistics | `CA40` pneumonia |
| `ICD10` | ICD-10 (still used by most systems and insurers) | diagnoses, billing, statistics | `J18.9` pneumonia |
| `LOINC` | LOINC | lab tests and measurements | `8310-5` body temperature |
| `SNOMED` | SNOMED CT | clinical findings, procedures | `386661006` fever |

```pulse
ICD11 current = ICD11("1F40");
ICD10 dx = ICD10("J18.9");
LOINC test = LOINC("8310-5");
SNOMED finding = SNOMED("386661006");

echo current;
echo current.display;
echo dx;
echo dx.code;
echo dx.system;
echo dx.display;
echo test.display;
echo finding.display;
```

```output
1F40
Malaria due to Plasmodium falciparum
J18.9
J18.9
ICD10
Pneumonia, unspecified organism
Body temperature
Fever
```

`.display` gives the name from a small built-in table of common codes. It is empty for a
code that isn't in the table: the code is still valid.

### ICD-11 in more detail

ICD-11 codes have four characters before an optional dot: a digit or letter, a letter, a
digit, and a digit or letter, such as `1F40` (falciparum malaria), `5A11` (type 2
diabetes) or `BA00` (essential hypertension). A part after the dot adds detail: `1F40.0`.
To avoid confusion with 1 and 0, ICD-11 never uses the letters I and O.

ICD-11 can also combine codes, which is called **post-coordination**: `&` adds an
extension code (they start with `X`, for example severity or body side), and `/` links
two stem codes:

```pulse
ICD11 detailed = ICD11("1F40.0");
ICD11 combined = ICD11("2C25.0&XT8W");
echo detailed.display;
echo combined;
echo combined.system;
```

```output
Malaria due to Plasmodium falciparum
2C25.0&XT8W
ICD11
```

`detailed.display` falls back to the name of its stem, `1F40`, when the detailed code
isn't in the built-in table.

Hospitals are moving from ICD-10 to ICD-11 over several years, so you will often have
both. They are separate types in Pulse: an `ICD11` can't be compared with an `ICD10` by
accident, and writing an ICD-10 code where ICD-11 is expected is caught with a hint:

```pulse
ICD11 dx = ICD11("J18.9");
```

```output
example.pulse:1:18: error [CodeError] 'J18.9' is not an ICD-11 code (4 characters: a digit or letter, a letter, a digit, a digit or letter, then an optional '.' part, e.g. 1F40.0 or CA40); J18.9 looks like ICD-10: write ICD10("J18.9")
      1 | ICD11 dx = ICD11("J18.9");
        |                  ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain CodeError
```

### Mistyped codes are caught

ICD-10 and ICD-11 codes have a fixed shape, as described above.
LOINC and SNOMED CT codes end with a **check digit** worked out from the others, exactly
so that typing mistakes can be detected. Pulse checks it:

```pulse
LOINC temp = LOINC("8310-4");
ICD10 dx = ICD10("J189");
```

```output
example.pulse:1:20: error [CodeError] LOINC 8310-4 has the wrong check digit (expected 8310-5): mistyped?
      1 | LOINC temp = LOINC("8310-4");
        |                    ^
example.pulse:2:18: error [CodeError] 'J189' is not an ICD-10 code (a letter, two characters, then an optional '.' part, e.g. J18.9)
      2 | ICD10 dx = ICD10("J189");
        |                  ^

verification failed: 2 error(s); nothing was executed
for more about an error, run: pulse explain CodeError
```

A code read from a file or typed by a person is checked when it arrives, as a
`DataError` that `catch` can handle.

Codes of different systems never mix: comparing an `ICD10` with an `ICD11` or a `SNOMED` is a
`TypeError`, because `J18.9` and `233604007` are different kinds of thing even when they
mean the same disease.

## Try it

1. Work out the age in months of a baby born on 2026-05-01, on 2026-11-28.
2. Book a follow-up 6 weeks after today and print it.
3. Make an `ICD10` for malaria, `B54`, and an `ICD11` for malaria, `1F40`, and print both
   display names.

Next: [13. Files and data](13-files-and-data.md)
