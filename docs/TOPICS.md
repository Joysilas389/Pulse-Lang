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

**What Pulse adds:** units are part of the type, so `16 kg + 240 mL` (a weight plus a volume) does not compile, and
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
echo "Temperature: " + temperature;   // joining with + works as in Java
echo format(dose, decimals: 1);       // "246.0 mg"
String msg = 'MSH|^~\&|LAB|...
OBX|1|NM|...';                        // single-quoted text may span lines (PHP style)
```

**Patterns (regular expressions):**

```pulse
bool ok = bed.matches("[A-D][0-9]{1,2}");              // the whole text must match
List<Text> doses = note.find_all("[0-9]+ mg");         // every match
String safe = note.replace_all("0[0-9]{9}", "[phone]"); // $1, $2 refer to groups
```

A pattern written in the program is checked before it runs (`RegexError`).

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

Default values and short functions (lambdas):

```pulse
function mg paracetamol(Child c, mg/kg rate = 15 mg/kg) { return c.weight * rate; }
paracetamol(c);  paracetamol(c, 10 mg/kg);  paracetamol(c, rate: 10 mg/kg);
List<Child> febrile = ward.filter(c -> c.temperature >= 38 degC);   // or fn($c) => ...
echo ward.map(c -> paracetamol(c));
ward.sort_by(c -> c.age);   ward.any(...)   ward.all(...)   ward.count(...)
```

Recursion works as usual (`function int fact(int n) { ... fact(n - 1) ... }`).

**What Pulse adds:** the return type includes the unit, so a function that returns grams
where milligrams are expected is converted, and one that returns mL is refused. A lambda
that pulls out a confidential field is still caught (`PHILeak`).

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

Interfaces are called **protocols** (a clinical protocol is a promised way of doing
something); `interface` and `implements` also work. `private` and `protected` hide members:

```pulse
/** Every unit screens for sepsis the same way, so screens can be swapped. */
protocol SepsisScreen { function screen(Deidentified<Child> c): Text; }
agent PaedsScreen follows SepsisScreen { ... }
agent NeonatalScreen implements SepsisScreen { ... }
SepsisScreen s = new PaedsScreen();
class Child { private int reviews = 0; ... }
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
Set<Text> inUse = set(["A1", "A2"]);  inUse.add("A1");    // no duplicates
Queue<Child> line = queue();
line.push(child, priority: child.triage);                  // a triage queue
Child next = line.pop();                                   // emergency first, then in arrival order
```

## 12. Files and JSON

```pulse
String text = read_text("note.txt");
List<Child> ward = read_json("ward.json", as: List<Child>);  // units and limits checked
write_json("handover.json", report);
```

**What Pulse adds:** `"16 kg"`, `16000 g` or `{"value": 16, "unit": "kg"}` in JSON all become
16 kg. Writing confidential data to a file does not compile.

**HL7 v2 messages** (what most hospital systems still send, the hospital equivalent of XML):

```pulse
echo hl7_field(msg, "MSH-9.1");                       // ORU
for (obx in hl7_segments(msg, "OBX")) {
    echo hl7_field(obx, "OBX-3.2") + ": " + hl7_field(obx, "OBX-5");
}
```

**What Pulse adds:** values from patient segments (PID, NK1, PV1, ...) are confidential.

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
import fluids;                         // an installed library: pulse install fluids
```

Libraries are like Composer packages (PHP) or Maven dependencies (Java), listed in
`pulse.json`. **What Pulse adds:** a library is compiled with all the safety checks before it
is installed, and can't contain hidden Python code (`docs/LIBRARIES.md`).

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

**Documentation:** write `///` or `/** ... */` above a class, field, function, agent or
protocol. `pulse doc file.pulse` writes a clinical safety summary (Markdown): confidential
fields, physiological limits, agents and their rules, network functions and who may call
them.

**Logging:** `log("ward round done", level: "info")` (levels debug, info, warning, error)
goes to the screen's error stream and the audit log. Logging confidential data does not
compile.

**Random numbers** (for trial allocation): `random_seed(2026); random_int(1, 2);
shuffle(list);` Every call is recorded in the audit log, and agents cannot use them, so an
agent's advice is always repeatable.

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

Several computers sharing one database: `records("postgres://pulse@db.clinic.local/clinic",
encrypted: true)`. The password comes from `PULSE_DB_PASSWORD` (a password in the code does
not compile), connections to other computers must use TLS, and names are encrypted before
they reach the server. See `docs/POSTGRES.md`.

## 17. Web and other languages

```pulse
api function chart(String id): Child for "Doctor", "Nurse" { ... }
```

`pulse serve` answers JSON over HTTP for PHP, Java or JavaScript. **What Pulse adds:**
confidential results only go to signed-in staff with the right role.

Calling other systems:

```pulse
String results = http_get("https://lab.example/api/results/LAB778");
http_post("https://pharmacy.example/api/orders", body: to_json(order), headers: {"X-Ward": "PICU"});
```

Failures are a `DataError` you can catch. Sending confidential data does not compile, and
agents cannot call the web.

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

## 22. Pattern matching, contracts and state machines (v2.7)

Most languages have a `match` (Rust, Kotlin, Scala, Python 3.10), design by contract (Eiffel,
Ada/SPARK, D) and state machines as a library or a pattern. Pulse builds them in and checks
them before running.

```pulse
var points = match rr {                          // pattern matching
    < 9 breaths/min                    -> 3
    9 breaths/min ..< 12 breaths/min   -> 1
    >= 12 breaths/min                  -> 0
};

function mg dose(kg w) requires w > 0 kg ensures result <= 1 g {   // design by contract
    return min(w * 15 mg/kg, 1 g);
}

machine Specimen {                               // a state machine
    states collected, received, resulted, rejected;
    final resulted, rejected;
    event receive: collected -> received;
    event result: received -> resulted;
    event reject: collected, received -> rejected;
}

unit gtt = 0.05 mL;                              // your own units
retry 3 times every 5 s backoff 2 { ... }        // retry with exponential backoff
var total = outputs |> .filter(v -> v > 0 mL) |> sum;              // pipelines
```

**What Pulse adds:** number bands in a `match` are proved to have no gaps or overlaps (a
classic bug in early-warning scores); literal calls that break a `requires` are refused before
running; a machine with an unreachable state or a dead end is refused; every machine move is
in the audit log; declared units are checked like built-in ones. Guide chapters 25 to 30.

## Still to come

| Topic | Plan |
| :--- | :--- |
| Concurrency (threads) | not planned: handlers run one at a time, which keeps clinical logic predictable |
| Compiling to a fast native program | partly done: the Rust bytecode engine (v2.0) runs every program about 37 times faster on loops |
| Quantities with measurement uncertainty (`5.4 mmol/L ± 0.2`) | planned |
