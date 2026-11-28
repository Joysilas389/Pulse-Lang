# Pulse topic by topic

Every programming language course covers the same topics: variables, types, loops,
functions, classes and so on. This guide goes through them in that usual order and shows
each one in Pulse, with a medical example. Java and PHP spellings work too (see
`docs/SPEC.md` §9a), and you can mix them with Pulse's own style.

Each section says what Pulse adds for medicine: the extra checks you would not get in
Java or PHP.

## 1. Hello, world and comments

```pulse
// one-line comment
/* block comment */
echo "Ward round starting";          // or: print("Ward round starting")
```

## 2. Variables and constants

```pulse
var temperature = 38.6 degC;          // or: let temperature = 38.6 degC
degC threshold = 38 degC;             // typed, Java style
const MAX_DAILY = 60 mg/kg;           // can never change (ConstError)
```

**What Pulse adds:** constants for clinical limits that nobody can change by accident.

## 3. Data types

| General | Pulse | Medical example |
| :--- | :--- | :--- |
| integer, float | `Number` (`int`, `double`) | `int age = 4;` |
| number with a unit | `kg`, `mg`, `mL/h`, `mmol/L`, `mmHg`, ... | `kg weight = 16 kg;` |
| string | `Text` (`String`) | `String ward = "Paediatrics";` |
| boolean | `Bool` (`boolean`) | `bool fever = true;` |
| list or array | `List<T>` | `List<mg> doses = [240 mg, 240 mg];` |
| map or dictionary | `Map<K, V>` | `Map<Text, Number> beds = {"A": 12};` |
| enum | `enum` | `enum Triage { emergency, priority, queue }` |
| date | `Date` | `Date born = date("2022-03-14");` |
| clinical codes | `ICD10`, `LOINC`, `SNOMED` | `ICD10 dx = ICD10("J18.9");` |
| your own type | `class` | `class Child { ... }` |
| clinical meaning | `type` | `type SystolicBP = mmHg` |

**What Pulse adds:** units are part of the type, so `16 kg + 240 mg` does not compile, and
`0.5 g + 250 mg` is `750 mg`. A systolic pressure can't be mixed up with a diastolic one.
A LOINC or SNOMED code with a wrong check digit is caught as you type it.

## 4. Operators

```pulse
mg dose = weight * 15 mg/kg;          // + - * / %   units are worked out for you
bool give = fever && !allergic;       // && || !   (or: and, or, not)
dose += 10 mg;  count++;              // += -= *= /= ++ --
String band = score >= 7 ? "high" : "low";
```

## 5. Text

```pulse
String note = "  Pt has fever, no cough  ";
echo note.trim().lower();
echo "Dose: {dose} for {weight}";     // "{...}" puts values into text
echo note.contains("fever");
List<Text> parts = "T 38.9, HR 140".split(", ");
```

**What Pulse adds:** `mentions(note, "cough")` knows "no cough" means absent,
`extract(note, as: Vitals)` reads "T 38.9C, HR 140" into checked fields, and `redact(note)`
removes names, phones and dates.

## 6. Conditions

```pulse
if (temperature >= 39 degC) { echo "high fever"; }
elseif (temperature >= 38 degC) { echo "fever"; }
else { echo "no fever"; }

switch (child.triage) {
    case emergency -> echo "now";
    case priority -> echo "within 15 minutes";
    case queue -> echo "routine";
}
```

**What Pulse adds:** a switch over an enum must handle every value. If a new triage level
is added, Pulse lists every switch that forgot it (`MissingCase`).

## 7. Loops

```pulse
for (int i = 0; i < 3; i++) { echo "dose {i + 1}"; }
foreach ($ward as $child) { echo child.age; }      // or: for (Child c : ward), for c in ward
while (spo2 < 92 percent) { ... break; }
```

**What Pulse adds:** a loop that runs away is stopped (`LoopLimit`): clinical code must finish.

## 8. Functions

```pulse
function mg maxDaily(Child c) {                    // or: function maxDaily(Child $c): mg
    return c.weight * MAX_DAILY;
}
```

**What Pulse adds:** the return type includes the unit, so a function that returns grams
where milligrams are expected is converted, and one that returns mL is refused.

## 9. Classes and objects

```pulse
class Patient {
    confidential String name;
    kg weight limit 0.3 kg .. 400 kg;
    function bool isChild() { return this.age < 18; }
}
class Child inherits Patient { ICD10 diagnosis = ICD10("R50.9"); }
var c = new Child(name: "Ama", weight: 16 kg, age: 4);
```

**What Pulse adds:** `confidential` fields can never reach `print`, a file, a log or an AI
model, and Pulse checks this before the program runs (`PHILeak`). `limit` refuses
impossible values such as a 500 kg child, even when they come from data.

## 10. Errors and exceptions

```pulse
try {
    var kids = read_json("ward.json", as: List<Child>);
} catch (Exception e) {
    echo "could not read the ward list: " + e;
} finally {
    echo "done";
}
throw "weight is missing";
```

**What Pulse adds:** safety stops (an impossible value, a failed rule, a missing sign-off)
can never be caught and hidden.

## 11. Collections

```pulse
List<mg> doses = [240 mg, 250 mg];
doses.append(240 mg);  doses.sort();  echo sum(doses);      // 730 mg
Map<Text, Number> beds = {};  beds.put("A", 12);  echo beds.get("B", 0);
```

## 12. Files and JSON

```pulse
String text = read_text("note.txt");
List<Child> ward = read_json("ward.json", as: List<Child>);  // units and limits checked
write_json("handover.json", report);
```

**What Pulse adds:** `"16 kg"`, `16000 g` or `{"value": 16, "unit": "kg"}` in JSON all become
16 kg. Writing confidential data to a file does not compile.

## 13. Dates and time

```pulse
Date born = date("2022-03-14");
echo age_months(born);                 // calendar age
Date followUp = today() + 2 weeks;
wait(6 hours);                         // the program's clock, for dose schedules
```

## 14. Modules

```pulse
import "lib_fever.pulse";              // share classes, agents and functions between files
```

## 15. Testing

```pulse
test "maximum daily dose is 60 mg/kg" {
    assert maxDaily(new Child(name: "T", weight: 16 kg, age: 4)) == 960 mg;
}
test "impossible weights are refused" {
    assert throws "PhysiologicalLimit" { child.weight = 160 kg; }
}
```

Run them with `pulse test file.pulse`.

## 16. Databases

```pulse
records("ward.db");
save(child);
List<Child> children = find(Child);
```

**What Pulse adds:** every version is kept, every dose and the audit log are saved, and one
run is one transaction, so half-finished work is never stored. `records("clinic.db",
encrypted: true)` encrypts every record with the passphrase in `PULSE_DB_KEY`, and
`import ehr;` gives ready-made Patient, Encounter, Problem, Allergy, LabResult and other
record types.

## 17. Web and other languages

```pulse
api function chart(String id): Child for "Doctor", "Nurse" { ... }
```

`pulse serve` answers JSON over HTTP for PHP, Java or JavaScript. **What Pulse adds:**
confidential results only go to signed-in staff with the right role.

## 18. User interface

```pulse
var child = form(Child);
var task = choose("What would you like to do?", ["Admit", "Chart"]);
confirm(proposal, role: "Nurse");
```

`pulse app` turns these into a web page with sign-in.

## 19. Security and privacy

`confidential`, `.deidentify()`, `pseudonymize()`, roles with `signoff by "Nurse"`, patient
consent (`consent: List<Text>`), and the hash-chained audit log. In other languages these
are things you remember to do; in Pulse the program does not run without them.

## 20. Events

```pulse
on reading(Reading r) when r.spo2 < 92 percent {
    alert("SpO2 {r.spo2}: start oxygen", level: "critical", key: "spo2");
}
emit reading(r);
```

Like event listeners in Java or JavaScript. **What Pulse adds:** handlers get the earlier
readings for trends, an alert with a key isn't repeated until cleared (less alarm fatigue),
and alerts can't contain patient names.

## 20b. Working together: departments (special to Pulse)

```pulse
department Emergency   { staff "Nurse", "Doctor"; agents TriageAgent; }
department Paediatrics { staff "Doctor"; agents SepsisAgent; }
refer(child, to: Paediatrics, reason: "possible sepsis");
foreach (inbox(Paediatrics) as $r) { accept(r); }
handover(child, to: Ward3, note: "recheck lactate in 2 hours");
```

Like messages between parts of a program, but for patients: only the right staff can
accept, reasons can't contain names, and everything is saved and audited.

## 21. AI agents (special to Pulse)

```pulse
agent FeverAgent {
    function propose(Deidentified<Child> c): mg {
        var a = consult("Suggest a paracetamol dose for {c.weight}", expect: mg);
        return a.value because a.reason;
    }
    constraint ceiling(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg";
    }
    signoff by "Nurse", "Doctor"
}
```

Agents only see de-identified data, every answer needs a reason, rules fence every answer,
and a person signs off before anything is given. Specialist agents review each other with
`review` and `panel()`.

## Still to come

| Topic | Plan |
| :--- | :--- |
| Concurrency (threads) | not planned: handlers run one at a time, which keeps clinical logic predictable |
| Compiling to a fast native program | later (Pulse runs on Python today) |
