# 24. Cheat sheet

Everything in the guide on one page. The numbers in brackets are the chapters.

## Basics (1, 2)

| Write | Means |
| :--- | :--- |
| `echo "text";` or `print(a, b)` | show on screen |
| `// note` and `/* note */` | comments |
| `var x = 5;` or `let x = 5;` | a variable, type worked out |
| `kg weight = 16 kg;` or `let weight: kg = 16 kg` | a variable with its type |
| `const MAX = 4 g;` | a constant |
| `int`, `double`, `Number` / `String`, `Text` / `bool`, `Bool` | the basic types |
| `;` | optional at the end of a statement |
| `$name` | same as `name` (PHP) |

## Units (3)

| Write | Means |
| :--- | :--- |
| `16 kg`, `15 mg/kg`, `125 mL/hours`, `5.4 mmol/L` | quantities |
| `16 kg * 15 mg/kg` | `240 mg`: units are worked out |
| `0.5 g + 250 mg` | `0.75 g`: same kind converts |
| `dose.to(mcg)` | convert on purpose |
| `weight / 1 kg` | a plain number |
| `type SystolicBP = mmHg;` | a unit with a clinical meaning |
| `round(x, 1)`, `format(x, decimals: 2)`, `min`, `max`, `abs`, `floor`, `ceil`, `sqrt`, `pow`, `ln`, `exp`, `log10` | number helpers |

## Text (4)

| Write | Means |
| :--- | :--- |
| `"Dose {dose} for {c.age} years"` | put values into text |
| `'plain {text}'` | no interpolation; may span lines |
| `"Temp: " + t` | join (Java style) |
| `.length .upper() .lower() .trim() .contains() .starts_with() .ends_with()` | text methods |
| `.index_of() .replace() .substring(a, b) .split(", ") .is_empty()` | more text methods |
| `.matches(p) .find_all(p) .replace_all(p, r)` | patterns |
| `number("16.5")`, `is_number(t)`, `text(x)` | text and numbers |

## Decisions and loops (5, 6)

<!-- run: no -->
```pulse
if (t >= 39 degC) { ... } elseif (t >= 38 degC) { ... } else { ... }
String band = score >= 7 ? "high" : "low";
switch (triage) { case emergency -> ...; case priority, queue -> { ... } }
switch (code) { case "R50.9": ...; break; default: ... }
require dose <= 1 g else "over 1 g";

foreach ($beds as $bed) { ... }        for (String bed : beds) { ... }      for bed in beds { ... }
foreach ($map as $key => $value) { ... }
for (int i = 0; i < 3; i++) { ... }   while (spo2 < 92 percent) { ... }   break;  continue;
```

Operators: `+ - * / %`, `== != < <= > >=`, `&& || !` (or `and or not`),
`+= -= *= /= ++ --`.

## Functions (7)

<!-- run: no -->
```pulse
function mg dose(kg weight, mg/kg rate = 15 mg/kg) { return weight * rate; }   // Java
function dose(kg $weight): mg { ... }                                          // PHP
action dose(weight: kg) -> mg { ... }                                          // Pulse
function void announce(String bed) { ... }
dose(16 kg);  dose(16 kg, 10 mg/kg);  dose(weight: 16 kg, rate: 10 mg/kg);
list.filter(x -> x > 38 degC)   .map(...)   .any(...)   .all(...)   .count(...)   .sort_by(...)
```

## Collections (8)

| Write | Means |
| :--- | :--- |
| `List<mg> d = [240 mg, 250 mg];` | a list; `d[0]`, `d.length`, `sum(d)` |
| `.append .insert .remove_at .contains .index_of .first .last .slice .sort .reverse .clear .join` | list methods |
| `Map<Text, Number> m = {"A": 1};` | a map; `m["A"]`, `m.get(k, default)`, `m.has(k)`, `m.put`, `m.remove`, `m.keys()`, `m.values()` |
| `Set<Text> s = set([...]);` | no duplicates; `add`, `contains`, `remove`, `values` |
| `Queue<T> q = queue();` | `push(x, priority: p)`, `pop()`, `peek()`, `is_empty()` |
| `range(n)`, `range(a, b)` | numbers to loop over |

## Classes and OOP (9)

<!-- run: no -->
```pulse
class Patient {
    confidential String name;              // never leaves the program
    int age limit 0 .. 120;                // impossible values refused
    String ward = "General";               // default value
    private int reviews = 0;               // only usable inside the class
    function String describe() { return "{this.age} years"; }
}
class Child extends Patient {              // or: inherits
    function String describe() { return "child, " + super.describe(); }   // or parent::describe()
}
interface WarningScore { function int score(); }       // or: protocol
class PEWS implements WarningScore { ... }             // or: follows
var c = new Child(name: "Ama", age: 4);                // fields by name; 'new' optional
enum Triage { emergency, priority, queue }
```

## Errors (10)

<!-- run: no -->
```pulse
try { ... } catch (Exception e) { echo "problem: " + e; } finally { ... }
throw "weight is missing";
```

Safety stops (`PhysiologicalLimit`, `SafetyViolation`, `SafetyCage`, `LoopLimit`) can't be
caught. Exit codes: 0 fine, 1 didn't verify, 2 stopped while running.

## Privacy (11)

| Write | Means |
| :--- | :--- |
| `confidential String name;` | can't reach screen, file, log, alert, web or AI |
| `p.deidentify()` | a copy without confidential fields: `Deidentified<Patient>` |
| `pseudonymize(p.mrn)` | a stable code that can't be turned back into the value |
| `redact(note, names: [p.name])` | free text without names, phones, dates, ids |

## Dates and codes (12)

| Write | Means |
| :--- | :--- |
| `date("2022-03-14")`, `today()` | dates; `.year .month .day` |
| `seen + 2 weeks`, `followUp - seen` | date arithmetic |
| `age_years(born, on: d)`, `age_months`, `age_days` | calendar ages |
| `wait(6 hours)`, `now()` | the simulation clock |
| `ICD11("1F40")`, `ICD10("J18.9")`, `LOINC("8310-5")`, `SNOMED("386661006")` | checked codes; `.code .system .display` |

## Files and data (13, 14)

| Write | Means |
| :--- | :--- |
| `read_text`, `write_text`, `append_text`, `file_exists` | text files |
| `load(Child, from: "ward.csv")` | CSV rows into checked objects |
| `to_json(x)`, `from_json(t, as: T)`, `read_json(f, as: T)`, `write_json(f, x)` | JSON |
| `hl7_field(msg, "OBX-5")`, `hl7_segments(msg, "OBX")` | HL7 v2 |
| `load_fhir(Child, from: "bundle.json")`, `export_fhir(to: "out.json")` | FHIR |
| `extract(note, as: Vitals)`, `mentions(note, "rash")` | clinical text |

## Agents and AI (15)

<!-- run: no -->
```pulse
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        var a = consult("Suggest a dose for {c.weight}", expect: mg);
        return a.value because a.reason;
    }
    constraint perKg(mg dose, Deidentified<Child> c) { require dose <= c.weight * 15 mg/kg else "over 15 mg/kg"; }
    review second(mg dose) { if (dose > 500 mg) { object "high"; } }      // in another agent
    signoff by "Nurse", "Doctor"
}
var p = new FeverAgent().propose(child.deidentify());   // p.value p.status p.trace p.violations
signoff(p, by: "Nurse Akua");  administer(p);  panel(p, new OtherAgent());  resolve(p, by:, accept:, note:)
audit_log();  verify_audit();
doses_given(c, within: 24 hours)   total_given(c, within: 24 hours)   // inside constraints
```

## People, records, departments, events (16 to 18)

| Write | Means |
| :--- | :--- |
| `form(Child)`, `choose(q, options)`, `pick(list, show: "name")`, `confirm(p, role: "Nurse")` | ask a person |
| `records("ward.db")`, `records("clinic.db", encrypted: true)` | open saved records |
| `save(x)`, `find(Child)`, `id_of(x)`, `find_by_id(Child, id)`, `versions_of(x)` | saved records |
| `import ehr;` | ready-made Patient, Encounter, LabResult, ... |
| `department Emergency { staff "Nurse"; agents A; }` | a department |
| `refer(p, to: D, reason: "...")`, `handover(p, to: D, note: "...")`, `inbox(D)`, `accept(r)`, `responsible(p)` | teamwork |
| `on reading(Reading r) when r.spo2 < 92 percent { alert("...", level: "critical", key: "spo2"); }` | an event handler |
| `emit reading(r);`, `alerts()`, `clear_alert("spo2")` | events and alerts |

## Testing, modules, web (19 to 21)

| Write | Means |
| :--- | :--- |
| `test "name" { assert x == y else "message"; }` | a test (`pulse test`) |
| `assert throws "PhysiologicalLimit" { ... }` | test that something is refused |
| `/// doc` or `/** doc */` | documentation (`pulse doc`) |
| `log("msg", level: "info")` | a log line |
| `random_seed(n)`, `random_int(a, b)`, `shuffle(list)` | audited random numbers |
| `import "file.pulse";`, `import fluids;` | a module, a library |
| `api function f(kg w): mg for "Nurse" { ... }` | a web function (`pulse serve`, `pulse call`) |
| `http_get(url)`, `http_post(url, body: t, headers: m)` | call a web service |

## Commands

| Command | Does |
| :--- | :--- |
| `pulse run file.pulse` | check, then run (`--mock answers.json`, `--user Akua --role Nurse`) |
| `pulse check file.pulse` | only check |
| `pulse test file.pulse` | run the tests |
| `pulse doc file.pulse` | write the clinical safety summary |
| `pulse explain Kind` | explain an error |
| `pulse new name`, `pulse init` | start a project |
| `pulse install name`, `pulse remove name`, `pulse libs` | libraries |
| `pulse app file.pulse --staff staff.csv` | run as a web app |
| `pulse serve file.pulse`, `pulse call file.pulse f '{...}'` | web service |
| `argon` | the Pulse IDE |

## Words you will meet

| Word | Meaning |
| :--- | :--- |
| agent | a helper that proposes but never acts on its own |
| audit log | the tamper-evident record of everything important |
| constraint | a rule every agent proposal must pass |
| de-identify | remove the details that identify a patient |
| dimension | what a unit measures: mass, volume, time... |
| enum | a type with a fixed list of values |
| interpolation | putting values into text with `{...}` |
| method | a function that belongs to a class |
| PHI | protected health information: details that identify a patient |
| proposal | an agent's suggestion, waiting for rules and sign-off |
| protocol | a list of methods a class promises to have (an interface) |
| runtime error | a problem found while running, usually from data |
| taint | how Pulse tracks confidential data as it flows |
| verification | Pulse's check of the whole program before it runs |

Back to the start: [0. Start here](00-start-here.md)
