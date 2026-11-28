# 14. Medical language

A lot of medicine is written as free text: triage notes, ward round entries, referral
letters. Pulse has three built-in tools for clinical text. They are **deterministic**:
the same note always gives the same answer, they work offline, and no data leaves the
device. (For harder reading, an AI agent can help: chapter 15.)

| Tool | Does |
| :--- | :--- |
| `redact(text)` | removes names, phone numbers, emails, dates and record numbers |
| `extract(text, as: Class)` | reads measurements such as temperature and heart rate into an object |
| `mentions(text, "term")` | says whether a finding is present, absent or not mentioned |

## redact: remove identifying details

```pulse
String note = "Mrs. Ama Owusu, MRN KBTH-001234, phone 0244 123 456, seen 28/11/2026. "
            + "Email ama.owusu@example.com. Child named Kojo has fever.";
echo redact(note);
```

```output
[NAME], [ID], phone [PHONE], seen [DATE]. Email [EMAIL]. Child named [NAME] has fever.
```

You can also give the names you know, which catches them anywhere in the text, even
without a title such as "Mrs.":

```pulse
class Patient {
    confidential String name;
    confidential String note;
}
var p = new Patient(name: "Abena Mensah", note: "Abena Mensah brought by mother. abena is drowsy.");
echo redact(p.note, names: [p.name]);
```

```output
[NAME] brought by mother. [NAME] is drowsy.
```

`redact` is a **sanitiser**: its result is not confidential, so it can be printed, saved
or sent to an AI model, even when the original note was confidential, as above. Each
redaction is counted in the audit log.

Redaction follows common ways of writing these details. It is good, but not perfect: an
unusual name with no title and not given in `names:` can slip through. For real patient
data, combine it with the other protections in chapter 11.

## extract: measurements from a note

Write a class with the fields you want, and `extract` fills them in from the text:

```pulse
class Vitals {
    degC temperature;
    bpm heart_rate;
    percent spo2;
    mmHg systolic;
    mmHg diastolic;
    kg weight = 0 kg;      // a default: used when the note doesn't say
}

String note = "4yo, temp 101.8 F, HR 148, sats 91% on air, BP 92/58, wt not recorded";
Vitals v = extract(note, as: Vitals);
echo v;
echo v.temperature >= 38 degC;
```

```output
Vitals(temperature: 38.78 degC, heart_rate: 148 bpm, spo2: 91 percent, systolic: 92 mmHg, diastolic: 58 mmHg, weight: 0 kg)
true
```

The note said `101.8 F`, and the field is in `degC`, so Pulse converted it. The class's
`limit`s apply too. `extract` knows these field names and the usual ways of writing them:

| Field | Recognised as, for example |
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

A field that is not in the note uses its default. With no default, `extract` stops with
a `DataError`, which `catch` can handle.

## mentions: present, absent or not mentioned

Clinical notes say what is *absent* as often as what is present: "no rash", "denies
chest pain", "negative for blood". A simple text search for "rash" gets that wrong.
`mentions` understands negation:

```pulse
String note = "Fever 3 days. Cough present. No rash. Denies neck stiffness. Vomiting x2.";

foreach (["cough", "rash", "neck stiffness", "vomiting", "diarrhoea"] as $finding) {
    echo "{finding}: {mentions(note, finding)}";
}
echo note.contains("rash");
```

```output
cough: present
rash: absent
neck stiffness: absent
vomiting: present
diarrhoea: not mentioned
true
```

The plain `contains("rash")` says `true`, which is the wrong answer. `mentions` looks
for words such as "no", "denies", "without" and "negative for" up to five words before
the term, or "absent" after it, in the same sentence.

## A complete pipeline

A typical program redacts first, then extracts and checks findings, and only then
decides:

```pulse
class Arrival {
    confidential String name;
    confidential String note;
}
class Vitals {
    degC temperature;
    bpm heart_rate;
    int age;
}

var a = new Arrival(name: "Kojo Asare",
    note: "Kojo Asare, 2 years old, T 39.6, HR 172. Drowsy. Neck stiffness present. No rash.");

String safeNote = redact(a.note, names: [a.name]);
Vitals v = extract(safeNote, as: Vitals);

echo safeNote;
bool danger = v.temperature >= 38 degC && mentions(safeNote, "neck stiffness") == "present";
echo danger ? "EMERGENCY: possible meningitis, see now" : "routine triage";
```

```output
[NAME], 2 years old, T 39.6, HR 172. Drowsy. Neck stiffness present. No rash.
EMERGENCY: possible meningitis, see now
```

## Try it

1. Write a note with a name, phone number and date, and redact it.
2. Make a class with `resp_rate` and `spo2` and extract them from "RR 48, SpO2 89%".
3. Check whether "chest indrawing" is present in "No chest indrawing, mild wheeze".

Next: [15. Agents and AI](15-agents-and-ai.md)
