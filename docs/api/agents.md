# Agents, AI and the safety cage

Functions used with `agent` declarations. How agents, constraints and reviews are declared is
in the language reference: [Agents](../reference/agents.md). The tutorial is
[15. Agents and AI](../guide/15-agents-and-ai.md).

The life of a proposal:

```text
agent function returns  ->  constraints run  ->  blocked                    (a require failed)
   value because reason                     ->  conflict  -- resolve() ->  pending_signoff
                                            ->  pending_signoff -- signoff() / confirm() -> approved
                                                                                  -- administer() -> given
```

| Function | Summary |
| :--- | :--- |
| [`consult`](#consult) | ask an AI model, inside an agent function |
| [`Proposal<T>`](#proposal) | what an agent function returns |
| [`signoff`](#signoff) | a clinician approves a proposal |
| [`administer`](#administer) | act on an approved proposal |
| [`confirm`](people.md#confirm) | ask the person at the keyboard to approve or reject |
| [`panel`](#panel) | let specialist agents review a proposal |
| [`resolve`](#resolve) | a clinician settles a review conflict |
| [`doses_given`](#doses_given-and-total_given), [`total_given`](#doses_given-and-total_given) | dose history, inside constraints |
| [`given_doses`](#given_doses) | a patient's doses as text lines |

---

## consult

```text
consult(prompt: Text, expect: Type, tools: [action, ...] = []) -> Answer<Type>
```

Asks an AI model a question and gets back a checked answer. The result has `.value` (of type
`Type`) and `.reason` (`Text`). The model must give a reason; a function then returns
`a.value because a.reason`, so the reason becomes the proposal's trace.

`consult` is allowed **only inside an agent function**. Its answer is therefore always fenced
in by the agent's constraints and a clinician's sign-off.

**Parameters**

- `prompt` (*Text*): the question. It must not contain confidential data.
- `expect` (*type*, named): a unit (`mg`), `Number`, `Text`, `Bool`, or a class whose fields
  are of those types. An answer in another unit of the same kind is converted (`0.5 g` for
  `mg`); limits on class fields are checked.
- `tools` (*list of actions*, named, optional): top-level actions the model may call while it
  works out its answer, such as a formulary lookup. Their parameters and results must be units,
  `Number`, `Text` or `Bool`, so no patient record can be pulled through a tool. Each tool
  must also be declared once in the agent with `uses name, ...;` (v2.18), so the agent's
  permissions are visible in one place (and in `pulse audit`); any other tool is a
  `SafetyCage` error.

**Model and settings.** By default the model is Claude Opus 5.5 through the Anthropic API,
using `ANTHROPIC_API_KEY` from the environment. `PULSE_MODEL` and `PULSE_EFFORT` change the
model and effort; a model slower than `PULSE_MODEL_TIMEOUT` seconds (default 60) fails with
`ModelError`, which `catch` can route to a safe state. `pulse run --mock answers.json` answers from a file instead (see
[Command line](../cli.md#mock-answer-files)). Every call (prompt, answer and reason) is recorded
in the audit log.

**Errors**

- `SafetyCage` (before running): `consult` outside an agent function.
- `PHILeak` (before running): confidential data in the prompt, or a class with confidential
  fields as `expect`.
- `TypeError` (before running): an `expect` type that is not allowed, or a tool with object
  parameters.
- `ModelError` (catchable): no API key, the model could not be reached, or its answer is
  missing, in the wrong kind of unit, or has no reason.
- If the patient record has a `consent` field without `"ai"`, the model is never called and the
  proposal is `blocked`.

<!-- answers: [{"value": 0.24, "unit": "g", "reason": "15 mg/kg for a 16 kg child"}] -->
```pulse
class Child {
    confidential String name;
    kg weight;
}

agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        var a = consult("Suggest one paracetamol dose for a child weighing {c.weight}.", expect: mg);
        return a.value because a.reason;
    }
    constraint ceiling(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "over 15 mg/kg";
    }
}

var p = new FeverAgent().propose(new Child(name: "Abena", weight: 16 kg).deidentify());
echo p.value;
echo p.trace;
echo p.status;
```

```output
240 mg
15 mg/kg for a 16 kg child
pending_signoff
```

## Proposal

An agent function declared to return `T` gives a `Proposal<T>`. It can't be used as a `T`
until it is approved: to act on it, call `administer`.

| Member | Type | Meaning |
| :--- | :--- | :--- |
| `.value` | `T` | the proposed value (for display; acting needs `administer`) |
| `.trace` | `Text` | the reason given with `because` |
| `.status` | `Text` | `"blocked"`, `"conflict"`, `"rejected"`, `"pending_signoff"`, `"approved"` or `"administered"` |
| `.approved` | `Bool` | whether it has been signed off |
| `.violations` | `List<Text>` | the constraint messages that blocked it, as `constraint: message` |
| `.conflicts` | `List<Text>` | objections from reviews |
| `.reviews` | `List<Text>` | every review that ran |

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent DoseAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 60 mg/kg because "a mistaken daily total";
    }
    constraint ceiling(mg dose) {
        require dose <= 1 g else "more than 1 g in one dose";
    }
}
var p = new DoseAgent().propose(new Child(name: "Kojo", weight: 20 kg).deidentify());
echo p.status;
echo p.approved;
echo p.violations;
```

```output
blocked
false
[ceiling: more than 1 g in one dose]
```

## signoff

```text
signoff(p: Proposal, by: Text, role: Text = "") -> None
signoff(p: Proposal) -> None
```

A clinician approves a proposal. With sign-in (`pulse run --user ... --role ...` or `--staff`),
`signoff(p)` signs as the signed-in person. An agent that declares `signoff by "Doctor"` only
accepts sign-off from those roles.

**Errors**

- `SafetyCage` (before running): the first argument is not a proposal, or the role is not one
  the agent allows.
- `TypeError` (before running): `role:` without `by:`.
- `SafetyCage` (while running): the proposal is blocked, rejected, or has an open conflict.

## administer

```text
administer(p: Proposal) -> None
```

Acts on an approved proposal: prints `ADMINISTERED <value> (signed off by <name>)`, adds the dose
to the patient's history (for `doses_given`, `total_given`, `given_doses` and `export_fhir`)
and records it in the audit log. With `records()` open, the dose is saved.

**Errors**

- `SafetyCage`: the proposal is not approved (blocked, in conflict, or not signed off), or it
  was already administered (a proposal can be given only once).

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent DoseAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg";
    }
    constraint ceiling(mg dose) { require dose <= 1 g else "over 1 g"; }
}
var p = new DoseAgent().propose(new Child(name: "Abena", weight: 16 kg).deidentify());
signoff(p, by: "Nurse Akua");
echo p.status;
administer(p);
var q = new DoseAgent().propose(new Child(name: "Abena", weight: 16 kg).deidentify());
administer(q);
```

```output
approved
ADMINISTERED 240 mg (signed off by Nurse Akua)
example.pulse:16:11: runtime error [SafetyCage] proposal from DoseAgent.propose is 'pending_signoff'; it needs clinician signoff() before it can be administered
     16 | administer(q);
        |           ^
```

## panel

```text
panel(p: Proposal, reviewer: Agent, ...) -> None
```

Runs the `review` declarations of each reviewer agent that apply to the proposal. A review that
calls `object "..."` puts the proposal into `conflict`, and the objection is added to
`.conflicts`. A person must then `resolve` it before sign-off.

**Errors**

- `SafetyCage` (before running): a reviewer has no review for this kind of proposal.
- `TypeError` (before running): a reviewer is not an agent.

## resolve

```text
resolve(p: Proposal, by: Text, accept: Bool, note: Text) -> None
```

A clinician settles a conflict. `accept: true` moves the proposal to `pending_signoff`;
`accept: false` marks it `rejected`, and it can never be signed off. The decision and the note are recorded in the audit log.

**Example** for `panel` and `resolve`:

```pulse
class Patient {
    confidential String name;
    kg weight;
    mmol/L potassium;
}
agent FluidAgent {
    function mL proposeBolus(Deidentified<Patient> p) {
        return p.weight * 20 mL/kg because "20 mL/kg bolus";
    }
    constraint ceiling(mL v) { require v <= 2 L else "over 2 L"; }
}
agent RenalAgent {
    review potassium(mL v, Deidentified<Patient> p) {
        if (p.potassium > 5.5 mmol/L) { object "potassium is high: check the fluid"; }
    }
}
var pt = new Patient(name: "Kofi", weight: 60 kg, potassium: 6.1 mmol/L);
var prop = new FluidAgent().proposeBolus(pt.deidentify());
panel(prop, new RenalAgent());
echo prop.status;
echo prop.conflicts;
resolve(prop, by: "Dr Mensah", accept: true, note: "potassium-free fluid");
echo prop.status;
```

```output
conflict
[RenalAgent.potassium: potassium is high: check the fluid]
pending_signoff
```

## doses_given and total_given

```text
doses_given(patient, within: Quantity of time) -> Number
total_given(patient, within: Quantity of time) -> Quantity
```

How many doses of **this agent function** were administered to the patient within the last
`within` (on the program clock, see [`wait`](dates.md#now-and-wait)), and their total. Used in
constraints for schedules and daily maximums. With `records()` open, doses from earlier runs
count too.

**Errors**

- `SafetyCage` (before running): used outside a constraint.

```pulse
class Child {
    kg weight;
}
agent DoseAgent {
    function mg propose(Child c) {
        return c.weight * 15 mg/kg because "15 mg/kg";
    }
    constraint schedule(mg dose, Child c) {
        require doses_given(c, within: 4 hours) == 0 else "less than 4 hours since the last dose";
        require total_given(c, within: 24 hours) + dose <= c.weight * 60 mg/kg else "over 60 mg/kg in 24 hours";
    }
}
var c = new Child(weight: 16 kg);
var agent1 = new DoseAgent();
foreach (range(3) as $i) {
    var p = agent1.propose(c);
    if (p.status == "pending_signoff") {
        signoff(p, by: "Nurse Akua");
        administer(p);
    } else {
        echo "{now()}: {p.violations}";
    }
    wait(3 hours);
}
```

```output
ADMINISTERED 240 mg (signed off by Nurse Akua)
3 hours: [schedule: less than 4 hours since the last dose]
ADMINISTERED 240 mg (signed off by Nurse Akua) at 6 hours
```

## given_doses

```text
given_doses(patient) -> List<Text>
```

Every dose administered to the patient, one line each, with time, value, drug and who signed
it off. The drug name comes from the agent function's name (`propose_paracetamol` gives
`paracetamol`).
