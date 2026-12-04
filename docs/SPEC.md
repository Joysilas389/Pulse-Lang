# The Pulse Language Specification

**Version 1.10 (draft).** A beginner's guide to the whole language, with runnable examples,
is in `docs/guide/`. This document defines what a valid Pulse program is and what it
means. When the implementation and this document disagree, that is a bug in one of them.

Pulse runs a program in two phases:

1. **Verification.** The whole program is parsed and checked: types, units, PHI flow and
   the AI safety cage. If any error is found, *nothing runs*.
2. **Execution.** The verified program runs top to bottom.

---

## 1. Lexical structure

* **Comments:** `// to end of line` and `/* block */`.
* **Whitespace** is insignificant, except that a `(` or `[` that starts a new line begins a new
  expression instead of calling or indexing the previous line.
* **Identifiers:** a letter or `_`, then letters, digits or `_`. Case-sensitive.
* **Numbers:** `42`, `0.5`. No leading `.` (write `0.5`, not `.5`).
* **Strings:** `"..."` on one line. Escapes: `\n`, `\t`, `\"`, `\\`.
  `{expr}` inside a string inserts a value (see §6.4). Write `{{` and `}}` for literal braces.
* **Keywords (reserved):**
  `action agent and because break class confidential constraint continue else false for if
  import in inherits let limit none not object or require return review self true type while`

## 2. Program structure

A program is a sequence of **declarations** and **statements**, in any order.
Declarations (`class`, `agent`, `action`, `type`) are visible everywhere in the program,
including above where they are written. Statements run in order, top to bottom.

```pulse
import "shared/patients.pulse"   // file import (§9)
import security.privacy          // library import: accepted, currently ignored

type HeartRate = bpm             // nominal type (§4.3)
class Patient { ... }            // §7
agent Dosing { ... }             // §8
action dose_for(w: kg) -> mg { return w * 15 mg/kg }

let d = dose_for(70 kg)          // statements
print("Dose: {d}")
```

## 3. Types

| Type | Values | Example |
| :--- | :--- | :--- |
| `Number` | dimensionless numbers | `3`, `0.75` |
| a unit type | numbers with units | `mg`, `mg/kg`, `mL/hours`, `kg/m^2` |
| a nominal type | a unit type with a clinical meaning | `SystolicBP` |
| `Text` | strings | `"Ama"` |
| `Bool` | `true`, `false` | |
| `List<T>` | ordered lists | `[1 mg, 2 mg]` |
| `Map<K, V>` | key to value maps; `K` is `Text` or `Number` | `{"am": 5 mg}` |
| a class name | objects | `Patient` |
| `Deidentified<C>` | a class `C` object with its `confidential` fields removed | |
| `Proposal<T>` | an agent's proposed output of type `T` | |

There is no implicit conversion between types, except between units of the same dimension
(§4.2). `none` exists only as the result of actions that return nothing; it cannot be stored.

## 4. Units

### 4.1 Unit literals and unit types

A number followed by a unit on the same line is a quantity: `70 kg`, `15 mg/kg`, `2.5 mL/min`,
`22 kg/m^2`. Unit expressions combine unit names with `*`, `/` and `^n`.

| Dimension | Units |
| :--- | :--- |
| mass | `kg g mg mcg ng` |
| length | `m cm mm` |
| volume | `L dL mL uL` |
| time | `s ms min h hour hours day days` |
| amount | `mol mmol umol` |
| pressure | `Pa kPa mmHg cmH2O` |
| frequency | `bpm` |
| biological activity | `IU` |
| temperature | `degC` (no conversion to other scales) |
| ratio | `percent` |
| counts | `breaths beats` (so `22 breaths/min` is a rate, convertible to `bpm`) |

UCUM codes that are also valid names can be written as they are (v2.20): `ug` (= `mcg`),
`Cel` (= `degC`), `wk`, `mo`. FHIR and other outside data are read and written in UCUM (§8.7).

### 4.2 Dimensional rules

* `+`, `-`, `%`, comparisons, `min`, `max`: both sides must have the **same dimension**. The
  right side is converted to the left side's unit. `0.5 g + 250 mg` is `0.75 g`.
* `*` and `/` combine dimensions: `kg * mg/kg` is `mg`, `mg / (mg/mL)` is `mL`.
  Units cancel only *between* operands: `15 mg/kg` stays a ratio, it never becomes `0.000015`.
* A bare `Number` has no dimension. `dose > 4000` is an error when `dose` is in `mg`.
* `let x: mg = 0.25 g` converts to `250 mg`. Arguments, fields and return values are converted
  to their declared unit in the same way.
* `q.to(unit)` converts explicitly. It is an error if the dimensions differ.

### 4.3 Nominal types

`type SystolicBP = mmHg` makes a new type with the same unit but a distinct meaning.

* Values of two *different* nominal types cannot be added, subtracted or compared.
* A plain quantity (`120 mmHg`) can be used where a nominal type is expected.
* `*` and `/` drop the nominal type. `.to(unit)` drops it too, and is the explicit way to say
  "treat this as a plain pressure".
* `SystolicBP(120 mmHg)` constructs a value explicitly.
* **Identifiers (v2.20):** `type PatientId = Text;` makes a nominal text type. Plain text can
  be used where a `PatientId` is expected and a `PatientId` can be used as text, but two
  different identifier types never mix: passing, assigning or comparing a `DrugCode` as a
  `PatientId` is a `NominalTypeError`. It is checked before the program runs and costs nothing
  at run time. A nominal type based on anything other than a unit or `Text` is a `TypeError`.

## 5. Statements

```pulse
let name = expr                 // new variable; type inferred
let name: Type = expr           // new variable with a declared type
name = expr                     // reassign; must keep the same type
obj.field = expr                // set a field (checked against limits, recorded in the audit log)
list[i] = expr                  // replace a list element (0-based)
map[key] = expr                 // insert or replace a map entry
if cond { ... } else if cond { ... } else { ... }
for x in list { ... }           // over a List's items, or a Map's keys
while cond { ... }
break / continue                // inside a loop only
return expr                     // inside an action
return expr because "reason"    // inside an agent action (§8)
require cond else "reason"      // stop with SafetyViolation if cond is false
expr                            // usually a call, e.g. print(...)
```

* Conditions must be `Bool`. There is no "truthy" `0` or `""`.
* A name may be declared once per block. Inner blocks may shadow outer names.
* An empty `[]` or `{}` needs a declared type: `let xs: List<mg> = []`.
* An action with a return type must return on every path.
* A `while` loop that runs more than 10,000,000 times stops with `LoopLimit`.

## 6. Expressions

### 6.1 Precedence (lowest first)

`or` → `and` → `not` → `== != < <= > >=` → `+ -` → `* / %` → unary `-` →
call `f(...)`, member `.x`, index `[i]`.

### 6.2 Calls and arguments

Arguments may be positional or named, positional first: `dose_for(70 kg)`,
`signoff(p, by: "Dr. Owusu")`. Objects are always built with named fields:
`Patient(name: "Ama", weight: 71 kg)`.

### 6.3 Built-ins

| Built-in | Meaning |
| :--- | :--- |
| `print(a, b, ...)` | print values separated by spaces (an **output sink**: §10) |
| `text(x)` | `x` as `Text` |
| `pseudonymize(x)` | a stable, non-reversible `Text` token for `x` (keyed HMAC-SHA256); clears PHI taint |
| `round(q[, digits])`, `abs(q)`, `min(a, b, ...)`, `max(a, b, ...)` | numeric helpers that keep units |
| `signoff(p, by: "name")` | a clinician approves a `Proposal` (§8) |
| `administer(p)` | act on an approved `Proposal` |
| `audit_log()`, `verify_audit()` | print or verify the hash-chained audit log |
| `now()`, `wait(d)` | the program clock in hours, and moving it forward (§8.4) |
| `doses_given(c, within: d)`, `total_given(c, within: d)` | dose history, inside constraints only (§8.4) |
| `load(Class, from: "file.csv")` | read objects from a CSV file (§8.5) |
| `form(Class)`, `confirm(p, role: "Nurse")` | ask a person for an object, or for a decision (§8.6) |
| `load_fhir(Class, from: "bundle.json")`, `export_fhir(to: "file.json")` | read FHIR records; save given doses as FHIR (§8.7) |
| `redact(text, names: [...])`, `extract(text, as: Class)`, `mentions(text, "term")` | medical language tools (§8.9) |
| `records("ward.db")`, `save(obj)`, `find(Class)`, `id_of(obj)` | saved records (§8.10) |
| `given_doses(patient)` | the doses given to a patient, as text lines (§8.10) |
| `has_consent(p, "research")` | whether a record's `consent` list holds a purpose (§8.11) |
| `choose(question, options)`, `pick(list, show: "field")` | ask a person to choose an option or a record (§8.12) |
| `same_patient(a, b)` | whether two records belong to the same patient, without revealing who (§8.7) |

| On | Members |
| :--- | :--- |
| quantities | `.to(unit)` |
| `Text` | `.length`, `.upper()`, `.contains(t)` |
| `List<T>` | `.length`, `.contains(x)`, `.append(x)`, `[i]` |
| `Map<K, V>` | `.length`, `.has(k)`, `.get(k, default)`, `.remove(k)`, `.keys()`, `.values()`, `[k]` |
| `Proposal<T>` | `.value`, `.trace`, `.status`, `.approved`, `.violations` |
| objects | fields, actions, `.deidentify(standard: HIPAA_SAFE_HARBOR \| GDPR)` |

Reading a missing map key stops with `KeyError`. Use `.has` or `.get` to avoid it.

### 6.4 String interpolation

`"Dose: {dose} for {patient.age} years"` evaluates each `{expr}` and inserts its printed form.
Any expression may appear except one containing a string. Interpolation follows PHI rules:
a string built from confidential data is itself confidential.

## 7. Classes

```pulse
class Person {
    confidential name: Text
    age: Number
}

class Patient inherits Person {
    weight: kg limit 0.3 kg .. 400 kg     // physiological limit
    ward: Text = "general"                // default value
    action label() -> Text { return "Patient aged {self.age}" }
}
```

* Fields: `[confidential] name: Type [limit lo .. hi] [= default]`.
* A field without a default must be given when the object is built.
* `limit lo .. hi`: literal values outside the range are compile errors (`LimitError`). Computed
  values outside the range stop the program (`PhysiologicalLimit`).
* `inherits` copies the parent's fields and actions. A child object can be used where the
  parent type is expected. Actions may be overridden.
* Inside an action, `self` is the object.
* Every field update is appended to the audit log. Confidential values are recorded as
  `<redacted>`.

## 8. Agents and the safety cage

```pulse
agent DosingAgent {
    action propose(p: Deidentified<Patient>) -> mg {
        return p.weight * 15 mg/kg because "15 mg/kg loading dose"
    }
    constraint ceiling(dose: mg) {
        require dose <= 2 g else "exceeds 2 g single-dose ceiling"
    }
}

let proposal = DosingAgent().propose(patient.deidentify())
signoff(proposal, by: "Dr. Owusu")
administer(proposal)
```

### 8.1 Consulting an AI model

Inside an agent action, `consult(prompt, expect: T)` asks an AI model a question.

```pulse
let answer = consult("Suggest a loading dose for an adult weighing {p.weight}.", expect: mg)
return answer.value because answer.reason
```

* `T` is a unit type, `Number`, `Text` or `Bool`. The result has `.value: T` and `.reason: Text`.
* The model must answer in a unit of the same dimension as `T`. The answer is converted to `T`.
  An answer that is missing, in the wrong dimension, or has no reason stops with `ModelError`.
* `consult` is allowed **only inside agent actions**, so every model answer passes through the
  agent's constraints and clinician sign-off (`SafetyCage` otherwise).
* The prompt must not carry PHI (`PHILeak`): data sent to a model leaves the program.
* Every call is recorded in the audit log: model, prompt, answer and reason.
* By default the model is Claude Opus 5.5 through the Anthropic API (`ANTHROPIC_API_KEY`,
  optional `PULSE_MODEL` and `PULSE_EFFORT`). `pulse run --mock answers.json` answers from a
  JSON list instead, for offline use and tests.

**Tools.** `consult(prompt, expect: T, tools: [a, b])` lets the model call top-level actions
while it works out its answer, for example a formulary lookup or a daily-maximum rule.

* Every tool must be declared in the agent: `uses formulary, max_daily;` (v2.18). A tool
  that is not declared is a `SafetyCage` error; a declared name that is not a top-level
  action is a `NameError`. `pulse audit` lists each agent's tools.
* A model slower than `PULSE_MODEL_TIMEOUT` seconds (default 60) fails with `ModelError`,
  which is catchable: a program routes it to a safe state (see `examples/ai/triage/`).
* A tool must be a top-level `action` whose parameters and result are unit types, `Number`,
  `Text` or `Bool`. A tool that takes an object is rejected (`PHILeak` for objects that hold
  PHI, `TypeError` otherwise), so the model can never pull patient records through a tool.
* Quantities are sent to the model as a value and a unit of the right dimension, and are
  converted to the parameter's unit before the action runs.
* Each call is recorded in the audit log (`tool`: name, inputs, result). If a tool fails, for
  example a `require` inside it, the model is told the error and the program continues.
* In a `--mock` file, an entry `{"tool": "name", "input": {...}}` calls that tool; the next
  plain entry is the answer.

**Records.** `expect:` may also name a class whose fields are units, `Number`, `Text` or
`Bool` (no `confidential` fields: `PHILeak`). The model fills in every field; fields with a
default may be left empty (null). Each value is checked like a typed-in value, including
units and `limit`s, so `answer.value` is a real object of that class. This is how an agent
reads a clinical note into structured data: `consult("Read: {note}", expect: Findings)`.

### 8.2 Multi-specialist review

Other agents can review a proposal before anyone acts on it.

```pulse
agent NephrologyAgent {
    review kidney(dose: mg, p: Deidentified<Patient>) {
        if p.potassium < 3.5 mmol/L { object "correct hypokalaemia first" }
    }
}

panel(proposal, NephrologyAgent(), PharmacyAgent())
```

* `review name(value: T, extra...) { ... }` is declared inside an agent. Like a constraint, its
  first parameter is the proposed value and extra parameters bind to the proposing action's
  inputs. A review applies to a proposal when all of them can be bound.
* `object "reason"` records an objection. A failing `require` inside a review also counts as one.
  A review must contain at least one `object`. Reviews may use `consult()`.
* `panel(proposal, agent1, agent2, ...)` runs every applicable review of each agent. It is a
  verification error if a listed agent has no review for that proposal.
* If any review objects, the proposal's `status` becomes `conflict`, `conflicts` lists the
  objections, and `reviews` lists each reviewer's outcome (`agrees` or `objects`).
* `signoff` refuses a proposal with an open conflict. Only
  `resolve(p, by: "name", accept: true|false, note: "why")` settles it: `accept: true` returns it
  to `pending_signoff`, `accept: false` marks it `rejected`, which can never be signed off.
* Reviews, objections and resolutions are recorded in the audit log.
* A proposal already `blocked` by its own agent's constraints is not sent for review.

### 8.3 Rules

Verification rules:

1. An agent action must declare a return type `T`. Calling it returns `Proposal<T>`.
2. Its parameters may not be a class with `confidential` fields: use `Deidentified<C>`.
   Arguments may not carry PHI.
3. Every `return` must have `because "reason"` (`Explainability`). The reason may not contain PHI.
4. For every agent action returning `T`, at least one `constraint` must accept `T` (`SafetyCage`).
5. A constraint's first parameter is the proposed value. It has at least one `require` and
   cannot `return`.
6. A constraint may take **extra parameters** that bind to the agent action's inputs. Each one
   binds to the first action parameter of a compatible type, so a constraint can check a
   proposal against the patient it is for:
   ```pulse
   constraint weight_based(volume: mL, p: Deidentified<Patient>) {
       require volume <= p.weight * 30 mL/kg else "more than 30 mL/kg"
   }
   ```
   A constraint guards an action only if all its extra parameters can be bound. Extra
   parameters may not be raw PHI types.
7. `signoff` and `administer` accept only a `Proposal`.

Runtime rules:

1. After an agent action returns, **every** constraint whose parameter type matches is run.
   Every failing `require` is collected. If any fail, the proposal's `status` is `blocked`
   and its `violations` list them. Otherwise it is `pending_signoff`.
2. `signoff` on a blocked proposal stops with `SafetyCage`. Otherwise status becomes `approved`.
3. `administer` on a proposal that is not `approved` stops with `SafetyCage`.
4. Proposals, sign-offs and administrations are recorded in the audit log.

### 8.4 Time and dose schedules

Programs have a clock that starts at `0 hours`. `wait(6 hours)` moves it forward (it is a
simulation clock: nothing actually sleeps) and `now()` reads it in hours. `wait` is not allowed
inside agents.

`administer(p)` records the dose in a history: the agent action that proposed it, the patient
(the first object among the action's inputs, the same before and after `.deidentify()`), the
value and the time. Inside a constraint:

* `doses_given(c, within: 24 hours)` counts doses of *this action* given to patient `c` in the
  last 24 hours (a rolling window: a dose exactly 24 hours ago no longer counts);
* `total_given(c, within: 24 hours)` adds them up, in the unit of the constraint's value.

```pulse
constraint schedule(dose: mg, c: Deidentified<Child>) {
    require doses_given(c, within: 4 hours) == 0 else "the last dose was less than 4 hours ago"
    require doses_given(c, within: 24 hours) < 4 else "already 4 doses in 24 hours"
    require total_given(c, within: 24 hours) + dose <= c.weight * 60 mg/kg else "over 60 mg/kg in 24 hours"
}
```

A proposal can be administered only once (`SafetyCage`).

### 8.5 Reading data from files

`load(Child, from: "children.csv")` returns a `List<Child>`. The path is relative to the
`.pulse` file. The first row names the fields; columns that are not fields are an error.
Each cell is read as its field's type: `16 kg` or `12000 g` for a `kg` field (a bare `16`
means the field's own unit), `yes`/`no` for `Bool`. Every row goes through the same checks as
a literal object, including `limit`s, and errors name the file and row (`DataError`,
`PhysiologicalLimit`). Loaded objects carry PHI exactly like objects written in the program.

### 8.6 Asking a person: forms and confirmation

`form(Child)` asks a person to type in a `Child`; values are read and checked as in §8.5.
`confirm(p, role: "Nurse")` shows a pending proposal with its reason and asks the person to
approve or reject it, with their name. Approve signs the proposal off (`by: "<name> (Nurse)"`)
and returns `true`; reject sets the status to `rejected`, records the note and returns `false`.
A proposal that is blocked or in conflict is not shown and `confirm` returns `false`. Neither
built-in may be used inside an agent.

Under `pulse run` the questions are asked in the terminal. `pulse app file.pulse` serves the
program as a web page on this device (`http://127.0.0.1:8000`): forms and approve/reject
buttons appear on the page, and the program reruns from the start after each answer, with
model answers cached for the session.

### 8.7 FHIR hospital records

FHIR (R4) is the standard format hospital systems use to exchange records. A field says
where `load_fhir` reads it with `fhir "..."` after its type and limit:

```pulse
class Child {
    confidential name: Text  fhir "Patient.name"
    age: Number              fhir "Patient.age"      // from birthDate, at the Bundle's timestamp
    weight: kg limit 2 kg .. 80 kg   fhir "29463-7"  // a LOINC code: the latest such Observation
    temperature: degC        fhir "8310-5"
}
let children = load_fhir(Child, from: "ward.json")
```

* Without an annotation, common field names have defaults: `name`, `age`, `sex`, `weight`,
  `height`, `temperature`, `heart_rate`, `resp_rate`, `spo2`, `systolic`, `diastolic`, `egfr`,
  `creatinine`, `potassium`, `sodium`, `glucose`, `lactate`. A field with no source needs a
  default value (`FhirError` otherwise).
* A class reads one kind of record, judged from its sources: **Patient** (`Patient.id`,
  `.name`, `.age`, `.birthDate`, `.gender`, `.identifier`, plus LOINC codes, which read that
  patient's most recent Observation, including blood-pressure components); **Claim**
  (`Claim.id`, `.status`, `.use`, `.created`, `.patient`, `.provider`, `.insurer`,
  `.diagnosis`, `.total`, and `Claim.item` for a `List<Item>` field whose class reads
  `item.product`, `item.quantity`, `item.unitPrice`, `item.net`, `item.servicedDate`); or
  **MedicationAdministration** (`.id`, `.status`, `.medication`, `.dose`, `.patient`,
  `.effective`, `.performer`).
* Quantities are converted from UCUM (`Cel`, `mm[Hg]`, `/min`, `%`, `[lb_av]`, `[degF]`, ...)
  to the field's unit, and every object gets the usual `limit` checks. Errors name the file
  and the record, e.g. `ward.json Patient/p3: weight is missing` (`DataError`).
* Fields that identify a patient (`Patient.name`, `.identifier`, `.birthDate`,
  `Claim.patient`, `MedicationAdministration.patient`) must be `confidential` (`FhirError`).
* Each object remembers its FHIR reference (such as `Patient/p1`) outside its fields, so it
  is never printed. `same_patient(a, b)` compares these references; it works on
  de-identified objects and its result is not PHI.

`export_fhir(to: "file.json")` writes every dose given with `administer` as a FHIR
`MedicationAdministration` in a Bundle: the medicine (from the agent action's name, without
`propose_`), the patient reference, the time (the loaded Bundle's timestamp plus the
program clock), who signed it off, the agent's reason, and the dose in UCUM.

### 8.9 Medical language

Clinical notes are free text. Three built-ins work on them, deterministically:

* `redact(text, names: [p.name])` replaces names (those given, and "Mrs. Ama ...", "named
  ...", ...), phone numbers, emails, dates and record numbers with `[NAME]`, `[PHONE]`,
  `[EMAIL]`, `[DATE]`, `[ID]`. Like `deidentify()`, it is a **sanitizer**: its result is not
  PHI, so it may be printed or sent to a model. The count of what was removed is audited.
  The rules cover common ways of writing these details; they are not a guarantee.
* `extract(text, as: Vitals)` reads measurements into an object: `age`, `temperature`
  ("T 38.9C", "temp 101.2 F"), `heart_rate` ("HR 140", "pulse 120 bpm"), `resp_rate`,
  `spo2` ("SpO2 91%", "sats 91"), `systolic`/`diastolic` ("BP 90/60"), `weight`, `height`,
  `glucose`. Units are converted (°F, lb, mg/dL) and `limit`s apply. A value that is not in
  the note uses the field's default, or stops with `DataError`. The class may not have
  `confidential` fields. The result is PHI if the text was.
* `mentions(text, "neck stiffness")` is `"present"`, `"absent"` (a negation such as "no",
  "denies", "without", "negative for" up to five words before it, or "absent" after it, in the
  same sentence) or `"not mentioned"`. The result is PHI if the text was.

A typical pipeline: `let note = redact(record.note, names: [record.name])`, then `extract`
and `mentions` on `note`, then an agent that consults with `note` in its prompt.

### 8.10 Saved records

`records("ward.db")` opens (or creates) a record file next to the program; call it once,
in the main program. Then:

* `save(obj)` stores an object. The first save gives it an id such as `Child/1` (objects
  loaded from FHIR keep their FHIR id); saving it again stores a new version and keeps the
  old one. De-identified copies cannot be saved.
* `find(Child)` returns every saved `Child`. A field added to the class later must have a
  default value.
* `id_of(obj)` is the saved object's id, as `Text`. It is not PHI, so records can point to
  each other, e.g. `VitalsRecord(of: id_of(child), ...)`.
* Every dose given with `administer` is stored too, so `doses_given` and `total_given` see
  doses from earlier runs (by wall-clock time), and `given_doses(child)` lists them.
* The audit log is appended to the file, with its hash chain continuing across runs.

One run of a program is one **transaction**: if it stops with an error, nothing it saved is
kept. In `pulse app`, a task is saved when the program reaches its end.

The file is SQLite and holds confidential fields as written: protect it like any patient
record. Pulse does not encrypt it.

### 8.11 Roles and consent

An agent may say who can approve its proposals:

```pulse
agent FeverAgent {
    ...
    signoff by "Nurse", "Doctor"
}
```

Then `signoff(p, by: "...", role: "...")` needs a listed role (`SafetyCage`, checked before
running when the role is written in the code), and `confirm(p)` refuses a person whose role
is not listed. The person running the program is given by `pulse run --user "Akua" --role
Nurse`, or by signing in to `pulse app --staff staff.csv` (columns `name`, `role`, `pin` or
`pin_sha256`); their name is used for sign-off and recorded in the saved audit log.

**Consent.** A class may have a field `consent: List<Text>` listing what the patient agreed
to. If an object passed to an agent action that uses `consult()` has a `consent` list
without `"ai"`, the model is not called: the proposal is `blocked` with the violation
`consent: the patient has not consented to AI ("ai")`. `has_consent(p, "research")` checks
any other purpose in code.

### 8.12 Choosing and picking

`choose("What would you like to do?", ["Admit a child", "View a chart"])` asks a person to
pick one option and returns it; `pick(children, show: "name")` shows the given field of each
record and returns the chosen record. `pick` may show a confidential field, because it is
how staff find a patient; every pick is recorded in the audit log as a `view` of that
record, with who did it. Neither may be used inside an agent. In `pulse app` they are
buttons, in the terminal numbered lists. Together with `form` and `confirm`, they make a
program into a small multi-page application.

### 8.8 Money

`GHS`, `USD`, `EUR`, `GBP`, `NGN` and `KES` are units. Each currency is its own dimension, so
`120 GHS + 5 USD` is a `UnitError`; there is no automatic exchange rate. Claim totals and
item prices load as money.

## 9. Imports

* `import "path/file.pulse"` includes the **declarations** of another file. The path is
  relative to the importing file, and `.pulse` may be omitted. Each file is included once,
  even if imported repeatedly or in a cycle.
* An imported file may contain only declarations and imports. Top-level statements there
  are an `ImportError`.
* `import ehr` loads Pulse's standard EHR record types (§9g). Other library names
  (`import a.b.c`) are accepted for forward compatibility; they load nothing and produce a
  warning.

## 9a. Java and PHP style

Pulse accepts the spellings Java and PHP programmers already know. Both styles mean exactly
the same thing and may be mixed in one file; every safety check applies to both.

| Pulse style | Java / PHP style |
| :--- | :--- |
| `let x = 5` | `var x = 5;` or `Number x = 5;` or `int x = 5;` |
| `let names: List<Text> = []` | `List<String> names;` (no value: `0`, `""`, `false`, `[]`, `{}`, `0 mg`) |
| `action f(c: Child) -> mg { }` | `function f(Child $c): mg { }`, `function mg f(Child c) { }`, `mg f(Child c) { }` |
| `name: Text` field | `String name;` |
| `and`, `or`, `not` | `&&`, `\|\|`, `!` (`!` binds tighter than `==`, as in Java) |
| `none`, `self` | `null`, `this` |
| `else if` | `elseif` |
| `for x in xs { }` | `for (x in xs)`, `for (Child c : ward)`, `foreach ($xs as $x)`, `foreach ($map as $k => $v)` |
| `while c { }` | `while (c) { }`; also `for (int i = 0; i < n; i++) { }` |
| `x = x + 1` | `x++`, `++x`, `x += 1`, `x -= 1`, `x *= 2`, `x /= 2` (also `--`) |
| `if c { a } else { b }` as a value | `c ? a : b` (both sides must have the same type) |
| `print(x)` | `echo x;` |
| `Child(name: "A")` | `new Child(name: "A")` |
| `==`, `!=` | `===`, `!==` also accepted (Pulse comparisons are already strict) |

Other details:

* **Semicolons** are optional everywhere.
* **`$`** before a name is allowed and ignored: `$c` is `c`.
* **Single quotes** make plain text without `{interpolation}`: `'50% {not a value}'`.
* **Type names:** `int`, `integer`, `long`, `float`, `double` (and `Integer`, `Double`, ...) mean
  `Number`; `String`/`string` mean `Text`; `boolean`/`bool` mean `Bool`; `ArrayList` means
  `List`; `HashMap` means `Map`; `void` as a return type means no value. Units remain types:
  `mg dose = 240 mg;`.
* **`public`** may be written before members and functions. It changes nothing: Pulse has no
  private members. Patient data is protected with `confidential` instead.
* Named arguments stay Pulse style: `new Child(name: "Ama", weight: 16 kg)`.
* `null` cannot be stored in a variable, as before: Pulse has no null values to forget to check.

### Errors you can handle: try, catch, throw

```pulse
try {
    let rows = load(Child, from: "ward.csv");
} catch (Exception e) {          // or: catch (e)
    echo "could not read the ward list: " + e;
} finally {
    echo "done";
}
throw "weight is missing";       // stops the program unless caught
```

`e` is the error message as `Text`. `throw` takes `Text` and must not contain confidential
data (`PHILeak`). `catch` handles `Thrown`, `DataError`, `KeyError`, `IndexError`,
`ArithmeticError` and `ModelError`. **Safety stops can never be caught**: a
`PhysiologicalLimit`, `SafetyViolation`, `SafetyCage` or `LoopLimit` always ends the run, so
no program can hide a failed safety rule. Every caught error is written to the audit log
(kind and line only). `finally` always runs, also after `return`, `break` or `continue`.

## 9b. Everyday tools

**Text** methods: `upper()`, `lower()`, `trim()`, `contains(t)`, `starts_with(t)`,
`ends_with(t)`, `index_of(t)` (-1 if absent), `replace(a, b)`, `split(sep)` → `List<Text>`,
`substring(start[, end])`, `is_empty()`, and `.length`.

**List** methods: `append(x)`, `insert(i, x)`, `remove_at(i)` (returns the item),
`contains(x)`, `index_of(x)`, `first()`, `last()`, `slice(start[, end])` (a copy), `sort()`
and `reverse()` (in place; `sort` needs numbers, quantities or Text), `clear()`,
`join(sep)` (for `List<Text>`), `is_empty()`, and `.length`.

**Map** methods: `get(k, default)`, `has(k)`, `put(k, v)`, `remove(k)`, `keys()`, `values()`,
`is_empty()`, and `.length`.

Java spellings are accepted for the same methods: `startsWith`, `endsWith`, `indexOf`,
`isEmpty`, `removeAt`, `toUpperCase`, `toLowerCase`.

**Functions:** `number(text)` (a `DataError` if it is not a number), `is_number(text)`,
`range(n)` (0 to n-1), `range(a, b)` (a to b-1), `sum(list)` (keeps the unit:
`sum(doses)` is in mg), `sqrt(x)` (units with even powers only: `sqrt(4 m^2)` is `2 m`),
`pow(a, b)` (plain Numbers), `ln(x)`, `exp(x)`, `log10(x)` (plain Numbers; `ln` and `log10` of 0 or less stop with an `ArithmeticError`), `floor(x)`, `ceil(x)`, `round(x[, digits])`.

**Files** (paths are relative to the program file): `read_text(path)`,
`write_text(path, text)`, `append_text(path, text)`, `file_exists(path)`.

**JSON:** `to_json(value)` → `Text`; `from_json(text, as: Type)` and
`read_json(path, as: Type)` → a checked value of that type; `write_json(path, value)`.
The type may be a class, `Deidentified<C>`, `List<...>`, `Map<Text, ...>`, a unit, `Number`,
`Text` or `Bool`. Pulse writes a quantity as `{"value": 240, "unit": "mg"}`. When reading it
accepts `16` (in the declared unit), `"16 kg"`, `"16000 g"` or `{"value": 16, "unit": "kg"}`
and converts to the declared unit. Field `limit`s and missing fields are checked: bad data is
a `DataError` (which `catch` can handle), never a silently wrong value. Extra JSON keys are
ignored.

**Privacy:** writing to a file is an output, like `print`. Confidential data cannot be passed
to `write_text`, `append_text` or `write_json` (`PHILeak`); write a de-identified copy
instead. `to_json` of confidential data is itself confidential. Agents cannot write files.
Text read with `read_text` is not treated as confidential: read patient data into a class
with `confidential` fields instead.

## 9c. Working with other languages: api functions

A top-level function marked `api` can be called from PHP, Java, JavaScript or anything that
speaks HTTP and JSON:

```pulse
api function max_daily(kg weight): mg { return weight * 60 mg/kg; }
api function chart(String id): Child for "Nurse", "Doctor" { ... }
```

* `pulse serve file.pulse [--port 8080] [--staff staff.csv] [--mock answers.json]` runs the
  program's top level once (for example `records("ward.db")`), then answers
  `POST /api/<name>` with a JSON object of the parameters. `GET /api` lists the functions.
  `GET /` serves the program's own pages from `--web FOLDER`, or from a `web/` folder next to
  the program that has an `index.html`; the page to try every function is then `/explorer`
  (v2.22). Only regular, non-hidden files inside the folder, of known web types, are served.
* `pulse call file.pulse <name> '<json>'` runs one call and prints the reply, for PHP's
  `shell_exec` or Java's `ProcessBuilder`. `-` reads the JSON from standard input.
* Replies are `{"ok": true, "result": ...}` or
  `{"ok": false, "error": "<Kind>", "message": "...", "line": n}`. HTTP status: 200; 400 for
  bad input and caught errors; 401 not signed in; 403 wrong role; 404 unknown function;
  422 a safety stop or a broken contract (`ContractViolation`, `LimitError`); 502 the AI model
  failed. `pulse serve --audit FILE` appends every call and answer to a SHA-256 chained JSON
  Lines file; `pulse audit --verify FILE` finds any changed, deleted or moved entry (v2.17).
* Parameters are read with the same rules as `from_json` (§9b): units converted, limits and
  missing fields checked, unknown parameter names refused.
* **Sign-in:** headers `X-Pulse-User` and `X-Pulse-Pin`, or HTTP Basic auth, checked against
  the staff file. `for "Role", ...` limits a function to those roles.
* **Privacy:** an api function whose result can carry confidential data must name roles
  (`PHILeak` otherwise), so patient names only go to signed-in staff.
* An api function cannot use `form`, `confirm`, `choose` or `pick`: there is nobody to ask.
* Each call is one transaction on the saved records and is written to the audit log with
  the signed-in user. Calls are handled one at a time.
* `signoff(p)` with no `by:` signs as the signed-in person with their role. When someone is
  signed in (`pulse serve`, `pulse app --staff`, `pulse run --user`), `signoff(p, by:, role:)`
  with a different role than theirs is a `SafetyCage` error.
* The server speaks plain HTTP on 127.0.0.1 by default. Put it behind HTTPS before any data
  crosses a network.

See `examples/api/`: `fever_api.pulse`, `client.php` and `Client.java`.

## 9d. Constants, enums, switch, dates, codes and tests

**Constants.** `const MAX_DAILY = 60 mg/kg;` or `const int INFANT_MONTHS = 12;`. Assigning to
a constant is a `ConstError`. Top-level constants are visible in every function, agent and test.

**Enums.** `enum Triage { emergency, priority, queue }` declares a type with exactly those
values, written `Triage.emergency`. Enum values compare only with `==` and `!=`. In JSON,
CSV files and forms they are written as their names (`"priority"`, any capitalisation).

**Switch.** No fall-through: each case runs only its own statements.

```pulse
switch (child.triage) {
    case emergency -> { call_doctor(); return "now"; }
    case priority -> return "15 minutes";
    case queue -> return "routine";
}
switch (code) {              // Java's colon style also works; a final 'break;' is allowed
    case "R50.9":
        echo "fever";
        break;
    default:
        echo "other";
}
```

Labels may be values, `Triage.x`, or, when switching on an enum, bare value names. Several
labels share a case with commas. **A switch over an enum without `default` must handle
every value** (`MissingCase`), so adding a new triage level shows every place that must
deal with it. `break` and `continue` inside a switch belong to the surrounding loop.

**Dates.** Type `Date`. `date("2024-03-14")` (checked at compile time when written as text),
`today()` (the real date, moved on by `wait()`), `.year`, `.month`, `.day`. `date + 2 weeks`
and `date - 3 days` give dates (whole days only); `date - date` gives days; dates compare
with `<`, `<=`, ... `age_years(born)`, `age_months(born)` and `age_days(born)` give calendar
ages as plain Numbers, today or `on: <date>`. New time units: `week(s)`, `month(s)` and
`year(s)` (average lengths, for durations; use the age functions for ages).

**Clinical codes.** Types `ICD10`, `ICD11` (§9k), `LOINC` and `SNOMED`: `ICD10("J18.9")`, `LOINC("8310-5")`,
`SNOMED("38341003")`. The shape of an ICD-10 code is checked, and LOINC (mod 10) and SNOMED CT
(Verhoeff) check digits are verified, so a typing mistake is a `CodeError` at compile time
(or a `DataError` at runtime for codes read from data). `.code`, `.system`, and `.display`
(the name, from a small built-in table of common codes; empty if not listed). Codes of
different systems never mix.

**Tests.** Top-level `test "name" { ... }` blocks are skipped by `pulse run` and run by
`pulse test file.pulse`, each on its own, with top-level constants available.
`assert cond else "message";` fails the test with `AssertionFailed`;
`assert throws "PhysiologicalLimit" { ... }` passes only if that error happens inside.

## 9e. Departments, referrals and handovers

```pulse
department Emergency   { staff "Nurse", "Doctor"; agents TriageAgent; }
department Paediatrics { staff "Doctor", "Consultant"; agents SepsisAgent; }
```

A department names the staff roles who act for it and the agents that belong to it (they
must exist). Department names are values of the built-in enum `Department`
(`Paediatrics` or `Department.Paediatrics`), so `refer(p, to: Paediatrcs, ...)` is a
`NameError` and a `switch` over departments must cover them all.

Declaring a department adds the class `Referral` (fields `patient` (the record id), `kind`
(`"referral"` or `"handover"`), `from`, `to`, `reason`, `status` (`open`, `accepted`,
`declined`, `done`), `sent_by`, `handled_by`, `note`, `sent` (a `Date`)).

| Call | Does |
| :--- | :--- |
| `refer(patient, to: Dept, reason: "...", [from: Dept])` | sends a referral; returns it |
| `handover(patient, to: Dept, note: "...", [from: Dept])` | hands care over; once accepted, `responsible(patient)` is that department |
| `inbox(Dept)` | that department's open and accepted referrals |
| `accept(r)`, `decline(r, note:)`, `complete(r, note:)` | only staff with one of the department's roles, when someone is signed in (`SafetyCage` otherwise) |
| `responsible(patient)` | the department that accepted the latest handover, or `""` |
| `find_by_id(Class, id)` | a saved record by id, e.g. the patient of a referral (audited as a `view`) |

`from` defaults to the signed-in person's department (a `department` column in the staff
file, or `pulse run --department`). Reasons and notes must not contain confidential data
(`PHILeak`): the record id travels with the referral. With `records("file.db")` open,
referrals are saved records (every change keeps a version) and survive between runs, so
each department can work through its inbox in its own program or app. Agents cannot refer
or accept: they advise, staff act. Agents can ask other agents: an agent action may call
another agent's action and read its proposal's `value`, `status` and `trace`; the result
still has to pass the calling agent's own rules and sign-off.

## 9f. Events and alerts

```pulse
on reading(Reading r) when r.spo2 < 92 percent {
    alert("SpO2 {r.spo2}: start oxygen", level: "critical", key: "spo2");
}
on reading(Reading r, List<Reading> before) when before.length >= 2 { ... }   // trends
emit reading(r);
```

* `on <event>(Type value[, List<Type> before]) [when <condition>] { ... }` declares a
  handler at the top level. All handlers of one event take the same type. `before` holds
  the earlier values of that event (oldest first, up to 100).
* `emit <event>(value);` runs every handler whose `when` is true, in the order written,
  then remembers the value. Emitting an event with no handler is a `NameError` (with a
  "did you mean" hint). Agents cannot emit. Handlers that keep emitting each other are
  stopped after 20 levels (`LoopLimit`).
* `alert(message, level: "info" | "warning" | "urgent" | "critical", [key: "..."])` prints
  `ALERT [level] message`, adds an `Alert` (fields `message`, `level`, `key`, `status`,
  `at_hours`) to `alerts()`, and writes it to the audit log. **An alert with a key is not
  raised again while it is active**; `clear_alert(key)` clears it so it can fire again.
  Alert messages must not contain confidential data (`PHILeak`).
* For live data, receive readings with an `api function` (§9c) that emits them: handlers,
  earlier values and active alerts persist between calls while `pulse serve` runs.
* Handlers run one at a time, in order. Pulse has no threads.

## 9g. EHR record types and encrypted records

**`import ehr;`** brings in the standard record types: `Patient` (confidential `name`, `mrn`,
`phone`, `address`; `born`, `sex`, `consent`), `Encounter`, `VitalSigns`, `BloodPressure`,
`Growth`, `Problem` (an `ICD10` code), `Allergy`, `MedicationOrder`, `LabResult` (a `LOINC`
test), `ClinicalNote` (confidential text); the enums `Sex`, `Severity` and
`EncounterStatus`; and `is_allergic(allergies, drug)` (which knows drug families from a small
table, so a penicillin allergy also flags amoxicillin), `drug_family(drug)` and
`active_problems(problems)`. Records point to their patient by record id. The file is
`pulse/lib/ehr.pulse`; reading it is the best documentation.

**Encrypted records.** `records("clinic.db", encrypted: true)` encrypts the contents of every
record and every saved version with a key made from the passphrase in the `PULSE_DB_KEY`
environment variable (never in the code). A wrong or missing key is a `DataError`; opening an
encrypted file without `encrypted: true`, or turning on encryption for a file that already
has plain records, is refused. Any change to an encrypted record made outside Pulse is
detected. Ids, class names, times, doses and the audit log stay readable (they hold no
names). The cipher uses only Python's standard library (HMAC-SHA256 counter mode with
encrypt-then-MAC, PBKDF2 key) and has not been independently audited: also use device
encryption for real patient data.

**History.** `versions_of(record)` lists every saved version with when and by whom (audited
as a `view`).

Imported files may now contain top-level `const` declarations.

## 9h. Protocols, lambdas, collections, patterns and messages (v1.7)

**Recursion.** Functions may call themselves or each other. PHI analysis of recursive
functions reaches a fixed point: a recursive function is confidential only if some path
really returns confidential data.

**Protocols.** `protocol Name { function f(Params): Ret; ... }` declares functions without
bodies (`interface` is accepted). A class or agent declares `follows A, B` (or `implements`;
classes may also write `extends` for `inherits`). Each protocol function must be present
with the same parameter and return types (`ProtocolError`). A protocol can be used as a
type; calls dispatch on the actual object. When agents follow a protocol, calls through it
return `Proposal`s as usual.
JSON read into a machine (an api parameter or `from_json`) may not set `state` or `history`
to anything but the starting state; otherwise it is a `DataError` (v2.24).
A list literal in a declaration whose type is `List<P>`, for a protocol or class `P`,
takes `P` as its element type when every element is assignable to `P` (v2.23); otherwise
the element type is the nearest parent class or protocol all elements share.

**Private members.** `private` or `protected` before a field or function makes it usable
only inside its class (and subclasses) (`PrivateAccess`).

**Default parameters.** `function mg f(kg w, mg/kg rate = 15 mg/kg)`. Defaults are checked
against the parameter type, may not be confidential, and are evaluated at each call.

**Lambdas.** `c -> expr`, `(Child c) -> expr` or `fn($c) => expr`, only as the argument of
the list methods `filter`, `map`, `any`, `all`, `count` and `sort_by`. The lambda's result
taint flows into the method's result.

**Sets and queues.** `set(list)` gives a `Set<T>` (`add`, `contains`, `remove`, `values`,
`is_empty`, `.length`, `for` loops). `queue()` gives a `Queue<T>`: `push(x)` or
`push(x, priority: p)` where `p` is an enum value or number (lower enum position or number
first; ties in arrival order; items pushed without a priority come after those with one), `pop`, `peek`, `values`, `is_empty`.

**Patterns.** `text.matches(p)` (whole text), `text.find_all(p)` (`List<Text>`),
`text.replace_all(p, r)` (`$1` in `r` is group 1). Python regular-expression syntax. A
literal pattern is checked at compile time (`RegexError`); a bad pattern built at run time
is a `DataError`. In double-quoted text, `{6}` and `{2,4}` are repeat counts, not
interpolation, and an unknown escape such as `\d` keeps its backslash.

**Text.** `+` joins Text with a number, quantity, Bool, enum value, date, code, list, set or
map (`"Temp: " + 38.5 degC`). Single-quoted text may span lines.
`format(x, decimals: n)` formats a number or quantity with `n` decimals.

**Random.** `random_seed(n)`, `random_int(lo, hi)` (inclusive), `shuffle(list)` (a new
list). Each call is audited. Not allowed in agents, constraints or reviews (`SafetyCage`).

**Log.** `log(text, level: "info")`; levels `debug`, `info`, `warning`, `error`. Printed to
standard error as `[LEVEL] text` and audited. Confidential text, or a log inside a branch
that depends on confidential data, is a `PHILeak`.

**HTTP client.** `http_get(url, headers: map)` and `http_post(url, body: text, headers:
map)` return the response body as Text. `http(s)` only, 15 second timeout; a non-2xx answer
or network failure is a `DataError`. Confidential URL, body or headers are a `PHILeak`; not
allowed in agents (`SafetyCage`). The audit log records the method and URL without its
query string.

**HL7 v2.** `hl7_field(msg, "SEG-n[.c[.s]]")` returns the first repetition of that field of
the first such segment ("" if absent), with HL7 escapes decoded. `hl7_segments(msg, "SEG")`
returns those segments as Text, each usable as a message. Separators come from MSH. Values
from PID, PD1, NK1, GT1, IN1, IN2, MRG and PV1 (or from a field name that is not written
literally) are confidential.

**Doc comments and `pulse doc`.** `///` lines or a `/** ... */` block directly before a
declaration document it. `pulse doc file.pulse [-o out.md]` writes a Markdown clinical
safety summary: counts, confidential fields, records with limits, functions (api roles),
agents with their constraint and review rules, protocols, enums, departments, events and
tests.

**Not included (on purpose).** Threads and async (handlers run one at a time, which keeps
clinical logic predictable), a general `null` (missing values are explicit), reflection,
and namespaces (use `import "file.pulse"`).

## 9i. PostgreSQL records (v1.8)

`records("postgres://USER@HOST[:PORT]/DATABASE[?sslmode=MODE]", encrypted: true)` keeps
records in PostgreSQL instead of a SQLite file (`postgresql://` also works). Behaviour is
the same as SQLite: versions, doses, the audit hash chain, encryption with `PULSE_DB_KEY`,
and one transaction per run or api call. It needs the `pg8000` package; without it,
`records()` is a `DataError` that says how to install it.

- The password comes from `PULSE_DB_PASSWORD`. A password inside any `scheme://user:pw@`
  address written in the program is a compile error (`SecretInCode`); this also applies
  to `http_get` / `http_post`.
- `sslmode`: `verify-full` (default for other computers; `PULSE_DB_CA` names a private CA
  file), `require`, `prefer` (default for localhost) or `disable`. `prefer` and `disable`
  are refused for other computers. A literal address is checked at compile time.
- Tables are prefixed `pulse_`. Table creation, record numbers (`INSERT ... ON CONFLICT
  ... RETURNING`), record versions (`SELECT ... FOR UPDATE`) and audit appends (table
  lock) are safe with several computers writing at once.
- `find()` returns records in the order they were first saved.
- The audit log records the address without its query string.

Setup and a safety checklist for servers are in `docs/POSTGRES.md`.

## 9j. Libraries (v1.9)

`import name;` (a single lower-case name that is not a standard module such as `ehr`) loads
an installed library: `<project>/pulse_modules/name/<main>`, where the project is the nearest
folder at or above the program that holds `pulse.json` (else the program's own folder). A
library that is not installed is an `ImportError` with an install hint. Library files are
checked exactly like the program; a library may only contain declarations and `const`.
Installation, the registry format and the safety rules are described in `docs/LIBRARIES.md`.

The Argon IDE and its simulator are described in `docs/ARGON.md`. The simulator runs the
program with a throwaway file folder and database, no web or AI calls, nobody to ask, and an
8 second limit.

## 9k. Version 1.10 additions

* **`super` / `parent::`.** Inside a class method, `super.m(...)` (Java) or `parent::m(...)` (PHP)
  calls the parent class's version of `m` on the same object. Using it in a class without a
  parent, or for a method the parent doesn't have, is a `NameError`.
* **ICD-11.** Type `ICD11`: `ICD11("1F40.0")`. A stem code is four characters (a digit or letter, a
  letter, a digit, a digit or letter; never `I` or `O`) with an optional `.` part of one or two
  characters; post-coordination with `&` (extension codes, starting with `X`) and `/` (stem codes)
  is accepted. `.display` uses a small table and falls back to the stem's name. There is no check
  digit. An ICD-10-shaped code is refused with a hint.
* **Mixed lists.** A list literal whose items are different classes takes the nearest shared parent
  class or protocol as its element type.
* **Unit names.** A unit in a quantity literal that is also a variable in scope (`500 mL / h` with a
  variable `h`) is a `NameError`: write `(500 mL) / h` or rename the variable.
* **Rounding.** `round` and `format(..., decimals:)` round halves away from zero (244.5 → 245).
* `find()` on SQLite returns records in the order they were first saved, as on PostgreSQL.
* Answers piped into `form`, `choose`, `pick` and `confirm` are echoed, so a transcript reads like
  the terminal session.

## 9l. Version 1.10.1 and 1.11 additions

* **Text comparison.** `<`, `<=`, `>`, `>=` compare two Text values alphabetically (by character
  code), giving a Bool: `"J18" < "K00"` is true.
* **Logarithms.** `ln(x)`, `exp(x)`, `log10(x)` on plain Numbers.
* **Library dependencies.** `pulse install` installs a library's dependencies before checking it,
  so a library may `import` another library it depends on.
* **Foundation libraries** in the registry: `renal`, `vitals`, `scores`, `dosing`, `labs`,
  `terminology` (see `docs/LIBRARIES.md`).
* **Argon dot completion** (`docs/ARGON.md`).

## 9m. Version 1.12 additions

* **Clinical care libraries**: `growth`, `maternal`, `meds`, `oncology`, and `fluids` 1.1.0.
  `scores` 1.1.0 takes GCS from `gcs`; `labs` 1.1.0 leaves creatinine conversion to `renal`.
  A library's imports are visible to the program that imports it.
* **ehr**: `Immunization`, `Procedure`, `WHO_SCHEDULE`, `was_given(...)` and
  `vaccines_due(born, on, history)`.
* **Units** with several units below the line print as `mL/kg/h` (formerly `mL/kg*h`).
* An install that fails Pulse's checks names the file and line.

## 9n. Version 1.13 additions

* **Clinical trial libraries**: `trials`, `ecrf`, `safety`, `cdisc`, `standardize`. Libraries may
  declare agents; `standardize` declares `StandardizationAgent`, whose `Text` proposals are
  guarded by a codelist constraint.
* `examples/clinical-trial/` runs the whole pipeline with `--mock answers.json`.

## 9o. Version 1.14 additions

* **Bioinformatics libraries**: `sequence`, `genomics` (imports `sequence`), `variants`
  (imports `genomics`), `pharmacogenomics`. Positions are 1-based and inclusive, as in HGVS.
  `examples/genomics/` reads FASTA and VCF files and gives pharmacogenomic advice.
* A character that can't be lexed inside `{...}` in a double-quoted string is reported at its
  own line and column, with the hint that a literal `{` needs a single-quoted string.

## 9p. Version 1.14.1 additions (hardening)

* `declassify(value, reason: "...")` and `pulse audit` (section 10).
* Constructing a class that has **no** confidential fields from tainted values makes the whole
  object tainted (reading any of its fields gives a tainted value), instead of an error. A class
  that has confidential fields still refuses tainted values in its plain fields.
* `random_int`, `shuffle` and `random_seed` use Pulse's own xoshiro256** generator seeded with
  splitmix64, so a seed gives the same numbers on every platform and Python version.
* Number comparison (`==`, `<`, `<=`, `>`, `>=`) treats values as equal when they agree to about
  12 significant digits: a **relative** tolerance. (Before 1.14.1 any two values closer than
  1e-12 were equal, so 1e-13 == 0 was true.)
* `sha256(text)` gives the SHA-256 of a text as 64 hex digits. A hash of confidential data is
  still confidential.
* Libraries: `sequence`, `genomics`, `variants`, `pharmacogenomics`, `standardize`, `dosing`,
  `growth`, `oncology`, `maternal`, `meds`, `ecrf` and `cdisc` 1.1.0 (see LIBRARIES.md).

## 9q. Version 1.15 additions

* Built-ins `erf(x)` (error function) and `lgamma(x)` (log of the gamma function).
* The escape `\r` (carriage return) in strings, used as the HL7 v2 segment separator.
* Libraries: `stats`, `epi` (imports `stats`), `hl7`, `fhir` (imports `terminology`), `omop`
  (imports `terminology`), `openehr`, `dicom`, `dhis2` (imports `epi`), and `safety` 1.1.0
  (imports `epi`). `growth` 1.1.0 and `genomics` 1.1.0 now import `stats`. The dependency graph of
  the latest library versions must have no cycles.

## 9r. Version 2.0 additions

* `pulse run --engine rust` and `pulse test --engine rust` run a checked program on the Rust
  bytecode engine (`engine/`, see `docs/ENGINE.md`). All compile-time checks are unchanged and
  still run first. Output and runtime errors must be identical on both engines
  (`tools/engine_check.py`). A program that uses something the Rust engine does not run yet is
  run by the Python engine instead, before anything has run.
* Map keys that are numbers keep Python's text form when printed (`{1.0: a}`) on both engines.

## 9s. Version 2.1 additions

* `--engine auto` is the default for `pulse run` and `pulse test`: the Rust engine when it is
  built, otherwise Python, with no message when Python runs what Rust does not.
* `pulse fmt` tidies layout only; it refuses to write a file whose tokens would change.
* `pulse repl` checks each line as part of a whole program (the same errors as `pulse run`).
* Argon shows the type, units and confidentiality of the word at the cursor.

## 9t. Version 2.2 additions

* The Rust engine runs the whole language, including agents and the safety cage, the audit
  log (same entries, same hash chain), events, departments and the text tools.
* Services outside the language (`consult`, `form`, `choose`, `pick`, `confirm`, records,
  FHIR files, HTTP) are carried out by the Python host at the engine's request; every check,
  message and audit entry around them is the engine's (`docs/ENGINE.md`, "The host bridge").
* `return`, `break` and `continue` inside `try ... finally` run the `finally` block first, on
  both engines.
* An error raised while asking a person (for example "this call tried to ask a person")
  points at the call that asked.
* `today()` follows the simulated clock (`wait()`) on both engines.

## 9u. Version 2.7 additions: engineering for safety

The full rules are in `docs/reference/engineering.md`; the tutorial is `docs/guide/25-match.md`
to `30-worked-example.md`.

* **`match`** (an expression): `match subject { pattern, ... -> value ... else -> value }`.
  Patterns are values, ranges `a .. b` (both ends included) and `a ..< b` (top excluded), and
  comparisons `< e`, `<= e`, `> e`, `>= e`. For number and quantity subjects whose bounds are
  literals or top-level constants, the checker proves that no value is covered twice
  (`BandOverlap`) and, without `else`, that every value is covered (`MissingCase`, with the
  first gap and an example); a subject that is a field with a constant `limit` only needs its
  limit covered. Enum and Bool matches must handle every value; other subjects need `else`.
* **Contracts.** `requires cond [else msg]` and `ensures cond [else msg]` between a function's
  signature and body (`result` is the returned value in `ensures`); `invariant cond [else msg]`
  in a class, inherited by subclasses and checked after construction, after each non-private
  method returns and after outside assignments to its fields. Failures are `ContractViolation`
  (not catchable). Calls whose arguments are literals are checked against `requires` at
  compile time. Agent actions can't have contracts.
* **State machines.** `machine Name { states ...; final ...; event e(params): a, b -> c
  when guard { block }; event e: * -> c; on enter s { block } fields functions }` declares an
  enum `NameState` and a class `Name` with `state`, `history`, `can(event)`, `is_final()` and one
  function per event. The checker rejects unreachable states, non-final dead ends, events from
  final states, unknown or duplicate names, and assignments to `state`/`history`
  (`MachineError`). A disallowed event or false guard is a catchable `TransitionError`.
* **Unit declarations.** `unit gtt = 0.05 mL;` (a unit of an existing dimension) and
  `unit tablet;` (a new dimension). Known in the declaring file and in files that import it.
* **`retry N times [every T [backoff F]] { } [else [(e)] { }]`** repeats a block after
  catchable errors, waiting `T` (multiplied by `F` each time) on the simulated clock; after the
  last failure the error continues or the `else` block runs.
* **Pipelines.** `x |> f(a)` is `f(x, a)`, `x |> f` is `f(x)`, `x |> .m(a)` is `x.m(a)`; lowest
  precedence except `?:`.
* New error kinds: `BandOverlap`, `ContractViolation`, `MachineError`, `TransitionError`
  (catchable). `MissingCase` also covers incomplete matches.
* Both engines run every construct with identical output, errors and audit entries
  (`retry` and contracts run in a lowered form, `pulse/lowering.py`).

## 9v. Version 2.10 additions: traceability

The tutorial is `docs/guide/31-requirements.md`.

* **Declarations** (top level, also in imported files):
  `requirement NAME "text" [risk low|medium|high] [source "text"];` (risk defaults to
  medium) and `hazard NAME "text" [severity minor|serious|critical] [mitigated by NAME, ...];`
  (severity defaults to serious). `requirement` and `hazard` are declarations only when
  followed by a name and a string, so they remain usable as identifiers. Requirement and
  hazard names share one namespace (`NameError` on a duplicate). They are removed before type
  checking and never run on either engine.
* **Links:** `satisfies NAME, ...` after a function's return type and api roles (before
  `requires`), on methods and agent functions the same way, and after a class's name (and
  `follows` list); `verifies NAME, ...` after a test's name. Each name must be a declared
  requirement (`NameError`, with a suggestion; naming a hazard is a `NameError` too).
* **Checks (`TraceError`):** every requirement is named by at least one `satisfies` and at
  least one `verifies`; every hazard has at least one mitigation, each a declared requirement;
  a critical hazard must not be mitigated only by `risk low` requirements.
* **`pulse trace FILE [--md OUT] [--mock F]`** runs the tests on the Python engine and reports,
  per requirement (highest risk first), the satisfying code, the verifying tests with their
  results, and `verified` only when there is code and every verifying test passed; per hazard
  (most severe first), `controlled` only when every mitigation is verified. Exit code 0 when
  everything is verified and controlled, 2 otherwise, 1 on a compile error.

## 9w. Version 2.19 additions: device firmware

* **`safe STATE;`** in a machine (once): STATE becomes final, and the machine gains
  `fault(Text reason)` and the field `fault_reason` (`""` until a fault). `fault` moves to STATE
  from any state that is not final, records the state, sets `fault_reason` and runs
  `on enter STATE`; in a final state it does nothing (the safe state is latched). STATE must be
  a state of the machine and not its first one (`MachineError`).
* **`watchdog N ms|s|min;`** (once, N a whole number of ms from 1 to 2^32-1) needs `safe`
  (`MachineError`). It adds the field `ms watchdog_left` (starts at N), `feed()` (back to N) and
  `tick(ms dt)` (requires `dt >= 0 ms`): `watchdog_left` goes down by `dt`, and when it is
  under 0.5 ms it is set to 0 and the machine faults with `"watchdog timeout"`. Both do nothing
  once the machine is final. The resolution is 1 ms, as in C.
* The names a machine makes itself (`fault`, `fault_reason`; `feed`, `tick`, `watchdog_left`) are
  reserved only when `safe` / `watchdog` is written.
* **C target:** see `pulse build` in `docs/cli.md`: `-o NAME.c` writes `NAME.h` too; `int`
  values are `int64_t`, and an `int` field with a constant `limit` uses the smallest of
  `uint8_t`...`int32_t` that holds it; every assignment to a limited field in an event block
  is range-checked: out of range returns `PULSE_ERR_LIMIT` and latches the safe state, where
  Pulse itself stops with `PhysiologicalLimit`.

## 10. Privacy: PHI taint

A value is **tainted** (contains PHI) if it comes from:

* a `confidential` field,
* an object whose class has `confidential` fields, or a list or map holding such objects,
* any expression, variable, list, map, string interpolation, argument or return value that
  includes a tainted value,
* an assignment made inside an `if` or `while` whose condition is tainted (an *implicit flow*).

The checker follows data through actions. A tainted argument is traced inside the called
action, and any leak there is reported at the call site.

It is a verification error (`PHILeak`) to:

* pass a tainted value to `print`, or call `print` inside a branch with a tainted condition,
* store a tainted value in a non-`confidential` field,
* pass a tainted value to an agent action,
* read a `confidential` field of a `Deidentified<C>` value,
* put tainted data in a `require` message or a `because` reason.

Taint is removed only by:

* `.deidentify(...)`, which returns `Deidentified<C>` without the confidential fields,
* `pseudonymize(x)`, and
* `declassify(value, reason: "...")` (1.14.1), which releases one result worked out from
  confidential data. It is a `PHILeak` error when the reason is not a non-empty text literal,
  when the value uses a `confidential` field directly (outside a function call) or a variable
  initialised that way, or when its type carries PHI (a class with confidential fields, or a
  list or map of one). Every accepted call is recorded at compile time (`Symbols.declassified`:
  file, line, column, reason) and listed by `pulse audit`, and at run time in the audit log.

Non-confidential fields of a PHI-carrying object, such as `patient.weight`, are not tainted.

## 11. Errors

Verification errors stop the program before it runs. Runtime errors stop it where they occur.
`pulse explain <Kind>` describes each kind.

| Kind | When |
| :--- | :--- |
| `SyntaxError` | the text is not valid Pulse |
| `NameError` | unknown name, field, action or type (with a "did you mean" hint) |
| `TypeError` | wrong kind of value, missing argument, missing return |
| `UnitError` | dimensions do not match, unknown unit |
| `NominalTypeError` | two different nominal types mixed |
| `PHILeak` | confidential data could reach an output |
| `SafetyCage` | agent output not guarded, or proposal misuse |
| `Explainability` | agent output without `because` |
| `LimitError` | literal value outside a field's `limit` |
| `ImportError` | missing file, or statements in an imported file |
| `FhirError` | a class cannot be loaded from FHIR: a field with no source, an unknown source, or an identifying field that is not `confidential` |
| runtime: `Thrown` | a `throw "message"` that no `catch` handled |
| api: `Unauthorized`, `Forbidden` | an api call without valid sign-in, or from a role it is not `for` |
| `ConstError`, `MissingCase`, `CodeError` | a constant changed; a switch or match that forgets a value (or leaves a gap between bands); an invalid clinical code |
| `BandOverlap`, `MachineError` | two match bands cover the same value; a state machine that can't work as written |
| `ContractViolation` | a `requires`, `ensures` or `invariant` is false (at compile time for literal arguments; otherwise while running, not catchable) |
| runtime: `TransitionError` | a machine event not allowed in the current state, or a false `when` guard (catchable) |
| runtime: `AssertionFailed` | an `assert` was false (see `pulse test`) |
| runtime: `DataError` | a CSV file or form value could not be read into the class |
| runtime: `ModelError` | a `consult()` call failed or returned an unusable answer |
| runtime: `PhysiologicalLimit`, `SafetyViolation`, `SafetyCage`, `KeyError`, `IndexError`, `ArithmeticError`, `LoopLimit` | |

## 12. Not yet specified

Reserved for later versions: native compilation, `@realtime` timing bounds, memory regions,
capability tokens, `VitalStream` streaming types, quantities with measurement uncertainty
(`5.4 mmol/L ± 0.2`), and signed packages.
