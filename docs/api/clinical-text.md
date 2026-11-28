# Clinical text

Three deterministic tools for free-text notes. They work offline, the same note always gives
the same answer, and no data leaves the computer. For harder reading, an AI agent can help
([`consult`](agents.md#consult)).

| Function | Summary |
| :--- | :--- |
| [`redact`](#redact) | remove names, phone numbers, emails, dates and record numbers |
| [`extract`](#extract) | read measurements from a note into an object |
| [`mentions`](#mentions) | whether a finding is present, absent or not mentioned |

---

## redact

```text
redact(text: Text, names: List<Text> = []) -> Text
```

The text with identifying details replaced by `[NAME]`, `[ID]`, `[PHONE]`, `[EMAIL]` and
`[DATE]`. Names are found after titles (Mr, Mrs, Dr, ...), after phrases such as
"named", and anywhere for the names given in `names` (ignoring case).

`redact` is a **sanitiser**: its result is not confidential, even when `text` is, so it can be
printed, saved or sent to an AI model. The number of each kind of redaction is recorded in the
audit log.

**Parameters**

- `text` (*Text*): the note.
- `names` (*List&lt;Text&gt;*, named, optional): names known to be in the note, such as the
  patient's and relatives' names. Each name and its parts are removed wherever they occur.

**Returns** `Text`.

**Errors**

- `TypeError` (before running): an unknown named argument, or `names` that is not a
  `List<Text>`.

Redaction follows common ways of writing these details; it is good but not perfect. An
unusual name without a title and not given in `names` can slip through.

```pulse
class Patient {
    confidential String name;
    confidential String note;
}
var p = new Patient(name: "Abena Mensah",
    note: "Abena Mensah, MRN KBTH-001234, phone 0244 123 456, seen 28/11/2026. abena is drowsy.");
echo redact(p.note, names: [p.name]);
echo redact("Seen by Dr. Kwame Boateng, email k.boateng@example.com");
```

```output
[NAME], [ID], phone [PHONE], seen [DATE]. [NAME] is drowsy.
Seen by [NAME], email [EMAIL]
```

## extract

```text
extract(text: Text, as: Class) -> Class
```

Builds an object of `Class` from the measurements in a note. Each field is found by its name,
values are converted to the field's unit (`101.8 F` into `degC`), and the class's `limit`s are
checked. A field the note does not mention takes its default.

| Field name | Recognised as, for example |
| :--- | :--- |
| `age` | `4yo`, `4 years old`, `age 4` |
| `temperature` | `T 38.9`, `temp 101.2 F`, `38.5C` |
| `heart_rate` | `HR 140`, `pulse 120 bpm` |
| `resp_rate` | `RR 32`, `resp rate 40` |
| `spo2` | `SpO2 91%`, `sats 91` |
| `systolic`, `diastolic` | `BP 90/60` |
| `weight` | `wt 16 kg`, `weight 35 lb` |
| `height` | `height 110 cm` |
| `glucose` | `glucose 7.2 mmol/L`, `BG 130 mg/dL` |

**Parameters**

- `text` (*Text*): the note.
- `as` (*class*, named): the class to fill. Every field must be a number or quantity with one
  of the names above, or have a default.

**Returns** an object of `Class`.

**Errors**

- `TypeError` (before running): a field `extract` does not know how to find (and has no
  default), or a field that is not a number.
- `PHILeak` (before running): a confidential field. `extract` fills measurements only.
- `DataError` (catchable): a field without a default is not in the note.
- `PhysiologicalLimit`: a value outside a field's `limit`.

```pulse
class Vitals {
    degC temperature;
    bpm heart_rate;
    percent spo2;
    mmHg systolic;
    mmHg diastolic;
    kg weight = 0 kg;
}
Vitals v = extract("4yo, temp 101.8 F, HR 148, sats 91% on air, BP 92/58", as: Vitals);
echo v;
try {
    Vitals w = extract("drowsy, no obs yet", as: Vitals);
} catch (Exception e) {
    echo e;
}
```

```output
Vitals(temperature: 38.78 degC, heart_rate: 148 bpm, spo2: 91 percent, systolic: 92 mmHg, diastolic: 58 mmHg, weight: 0 kg)
note: 'temperature' is missing
```

## mentions

```text
mentions(text: Text, term: Text) -> Text
```

Whether a finding is `"present"`, `"absent"` or `"not mentioned"` in a note. Negation is
understood: words such as "no", "denies", "without" and "negative for" up to five words before
the term, or "absent" after it, in the same sentence, make it `"absent"`. Case is ignored.

**Parameters**

- `text` (*Text*): the note.
- `term` (*Text*): the finding, one or more words.

**Returns** `"present"`, `"absent"` or `"not mentioned"`.

```pulse
String note = "Fever 3 days. Cough present. No rash. Denies neck stiffness.";
foreach (["cough", "rash", "neck stiffness", "diarrhoea"] as $finding) {
    echo "{finding}: {mentions(note, finding)}";
}
```

```output
cough: present
rash: absent
neck stiffness: absent
diarrhoea: not mentioned
```
