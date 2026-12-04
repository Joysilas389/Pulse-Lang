# 15. Agents and AI

This chapter is the heart of Pulse. AI models such as Claude can give useful clinical
suggestions, but they can also be wrong, confidently. Pulse lets you use AI with a
**safety cage** around it:

1. The AI only ever sees **de-identified** data.
2. Every suggestion must come with a **reason**.
3. Every suggestion is checked by **rules** (constraints) you write.
4. A **person signs off** before anything is acted on.
5. Everything is written to a tamper-evident **audit log**.

Pulse checks all five before the program runs. A program that skips one doesn't run.

## Agents

An **agent** is like a class, but its job is to *propose*, never to act. Start with an
agent that doesn't use AI at all, so you can see the cage on its own:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
}

agent DoseAgent {
    function mg proposeParacetamol(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg per dose";
    }

    constraint ceiling(mg dose) {
        require dose <= 1 g else "more than 1 g in one dose";
    }
}

var child = new Child(name: "Abena", age: 4, weight: 16 kg);
var helper = new DoseAgent();
var p = helper.proposeParacetamol(child.deidentify());

echo p.value;
echo p.status;
signoff(p, by: "Nurse Akua");
echo p.status;
administer(p);
```

```output
240 mg
pending_signoff
approved
ADMINISTERED 240 mg (signed off by Nurse Akua)
```

Step by step:

- `agent DoseAgent { ... }` declares the agent.
- Its function takes `Deidentified<Child>`: only a de-identified child can go in.
- `return ... because "..."`: the value and the reason for it.
- `constraint ceiling(mg dose)` is a rule. After every proposal in `mg`, Pulse runs every
  matching constraint. A failed `require` blocks the proposal.
- Calling the agent gives a **proposal**, not a dose. `p.value` is the proposed value and
  `p.status` says where it is: `pending_signoff`, then `approved` after `signoff`.
- `administer(p)` acts on it, which only works once it's approved.

## The cage is checked before running

Each of these mistakes stops the program before it runs:

```pulse
class Child {
    confidential String name;
    kg weight;
}

agent DoseAgent {
    function mg propose(Child c) {                 // 1. not de-identified
        return c.weight * 15 mg/kg;                // 2. no reason
    }
}                                                  // 3. no constraint for mg

var child = new Child(name: "Abena", weight: 16 kg);
var p = new DoseAgent().propose(child);
administer(p);
```

```output
example.pulse:7:5: error [SafetyCage] agent action 'propose' proposes mg but no constraint guards mg outputs
      7 |     function mg propose(Child c) {                 // 1. not de-identified
        |     ^
        = hint: add e.g. 'constraint max_propose(x: mg) { require ... else "..." }'
example.pulse:7:25: error [PHILeak] agent action 'propose' accepts raw Child, which contains confidential fields
      7 |     function mg propose(Child c) {                 // 1. not de-identified
        |                         ^
        = hint: declare the parameter as Deidentified<Child>; agents may only see de-identified data
example.pulse:8:9: error [Explainability] agent action 'propose' returns a bare decision
      8 |         return c.weight * 15 mg/kg;                // 2. no reason
        |         ^
        = hint: every agent output needs a reasoning trace: 'return x because "..."'
example.pulse:13:33: error [PHILeak] confidential data passed to agent action DoseAgent.propose()
     13 | var p = new DoseAgent().propose(child);
        |                                 ^
        = hint: agents may only receive de-identified data

verification failed: 4 error(s); nothing was executed
for more about an error, run: pulse explain Explainability
```

## Blocked proposals

When a proposal breaks a rule, its status is `blocked` and `violations` says why. It can
never be signed off or given:

```pulse
class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
}

agent DoseAgent {
    function mg proposeParacetamol(Deidentified<Child> c) {
        return c.weight * 20 mg/kg because "20 mg/kg (a typo: should be 15)";
    }
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg for this child";
    }
}

var p = new DoseAgent().proposeParacetamol(new Child(name: "Abena", weight: 16 kg).deidentify());
echo p.status;
echo p.violations;
signoff(p, by: "Nurse Akua");
```

```output
blocked
[perKg: more than 15 mg/kg for this child]
example.pulse:18:8: runtime error [SafetyCage] cannot sign off a blocked proposal from DoseAgent.proposeParacetamol: perKg: more than 15 mg/kg for this child
     18 | signoff(p, by: "Nurse Akua");
        |        ^
```

Notice the constraint `perKg` takes a second parameter, the child. Pulse passes it the
same child the proposal was for, so a rule can depend on the patient: "at most 15 mg/kg
for *this* child".

## Asking an AI model: consult

Inside an agent function, `consult(question, expect: Type)` asks an AI model. The answer
has a `.value` of the type you asked for and a `.reason`:

<!-- answers: [{"value": 240, "unit": "mg", "reason": "15 mg/kg for a 16 kg child"}] -->
```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
    degC temperature;
}

agent FeverAgent {
    function mg proposeParacetamol(Deidentified<Child> c) {
        var answer = consult(
            "Suggest one oral paracetamol dose for a child aged {c.age} years, weighing {c.weight}, temperature {c.temperature}.",
            expect: mg
        );
        return answer.value because answer.reason;
    }

    constraint maxDose(mg dose) {
        require dose <= 1 g else "more than 1 g in one dose";
    }
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg for this child";
    }
}

var child = new Child(name: "Abena", age: 4, weight: 16 kg, temperature: 38.9 degC);
var p = new FeverAgent().proposeParacetamol(child.deidentify());
echo "Proposal: {p.value}, because {p.trace}";
echo p.status;
```

```output
Proposal: 240 mg, because 15 mg/kg for a 16 kg child
pending_signoff
```

What Pulse does around that one `consult` line:

- The question can't contain confidential data: putting `c.name` in it wouldn't even
  compile, and `c` is de-identified anyway.
- The model must answer with a value **in a unit of the right dimension** and a reason.
  If it answers "about 2 teaspoons" or gives no reason, that's a `ModelError`, not a
  silent wrong dose. An answer in grams is converted to mg.
- The answer still has to pass every constraint, and a person must sign it off.
- The question, the answer and the reason are written to the audit log.

`consult` is only allowed inside an agent, so AI advice can never skip the cage.

### Using Claude for real

By default `consult` asks Claude. Set your key once in your terminal (never in a
program, and never share it):

```sh
pip install anthropic
export ANTHROPIC_API_KEY=...         # from console.anthropic.com
pulse run fever.pulse
```

Each real call costs a little API credit.

### Using MedGemma, free and without a GPU

[MedGemma](https://huggingface.co/spaces/pedrottic/medgemma-2) is Google's open medical model.
A public Hugging Face Space runs it on Hugging Face's shared GPUs, so your phone or laptop only
sends the question and reads the answer. It works the same way in Termux on Android:

```sh
export PULSE_MODEL_PROVIDER=medgemma
export HF_TOKEN=hf_...               # optional: a free "read" token from huggingface.co/settings/tokens
pulse run examples/ai/medgemma/medgemma_triage.pulse
```

| Variable | Meaning |
| :--- | :--- |
| `PULSE_MODEL_PROVIDER` | `medgemma` to use the Space, `claude` (the default) for Claude |
| `HF_TOKEN` | Your Hugging Face token. Without it you share the anonymous quota (about 2 GPU minutes a day); with a free account you get about 5, with PRO about 40 |
| `PULSE_HF_SPACE` | Another Space with the same `chat` endpoint (default `pedrottic/medgemma-2`) |
| `PULSE_MEDGEMMA_MODEL` | `4b` (faster, the default) or `26b` (more accurate, uses more GPU time) |
| `PULSE_MODEL_TIMEOUT` | Seconds to wait (default 240 for a Space: the first call may wait while the GPU starts) |

Everything else stays the same. Only de-identified data reaches the prompt, the answer is
checked against the `expect:` type, and then it goes through the agent's constraints and sign-off.
Two things differ from Claude:

- MedGemma can't call Pulse actions, so `consult(..., tools: [...])` fails with a `ModelError`.
  Call the action yourself and put the result in the prompt, as the example does with NEWS2.
- MedGemma doesn't always answer in clean JSON. Pulse looks for the JSON in the reply and asks
  once more if it can't read it. If the second answer is also unreadable, or the free GPU time
  is used up, or the Space is asleep, `consult` fails with a `ModelError`. Catch it and hand
  the case to a person, as `triage` does in the example.

### Practising without AI: --mock

For learning and for tests, give Pulse the answers in a JSON file instead. Nothing is
sent anywhere and it costs nothing:

```sh
pulse run --mock answers.json fever.pulse
```

`answers.json` holds one answer per `consult` call, in order:

```json
[
  {"value": 240, "unit": "mg", "reason": "15 mg/kg for a 16 kg child"}
]
```

That's how the example above was run. Argon's simulator (chapter 22) also uses an
`answers.json` file next to your program if there is one.

## When the AI is wrong

Here the model suggests 500 mg for a 16 kg child. The rules catch it:

<!-- answers: [{"value": 500, "unit": "mg", "reason": "standard adult tablet"}] -->
```pulse
class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
}
agent FeverAgent {
    function mg proposeParacetamol(Deidentified<Child> c) {
        var answer = consult("Suggest one paracetamol dose for a child weighing {c.weight}.", expect: mg);
        return answer.value because answer.reason;
    }
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg for this child";
    }
}
var p = new FeverAgent().proposeParacetamol(new Child(name: "Abena", weight: 16 kg).deidentify());
if (p.status == "pending_signoff") {
    signoff(p, by: "Nurse Akua");
    administer(p);
} else {
    echo "Not given. The safety cage said: {p.violations}";
}
```

```output
Not given. The safety cage said: [perKg: more than 15 mg/kg for this child]
```

## Who may sign off: roles

`signoff by` lists the roles allowed to approve an agent's proposals. A sign-off by
anyone else is refused:

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg";
    }
    constraint ceiling(mg dose) { require dose <= 1 g else "over 1 g"; }
    signoff by "Nurse", "Doctor"
}
var p = new FeverAgent().propose(new Child(name: "Abena", weight: 16 kg).deidentify());
signoff(p, by: "Kwame", role: "Porter");
```

```output
example.pulse:13:31: error [SafetyCage] FeverAgent proposals must be signed off by Nurse or Doctor, not Porter
     13 | signoff(p, by: "Kwame", role: "Porter");
        |                               ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain SafetyCage
```

When someone runs the program, they say who they are with
`pulse run --user "Akua" --role Nurse fever.pulse`, or sign in to the web app (chapter
16). Their name goes into the audit log with every sign-off.

## The audit log

Every important step is written to the **audit log**. Each entry contains a fingerprint
(a hash) of the entry before it, like links in a chain, so changing or deleting any
entry later breaks the chain and is detected. `audit_log()` prints it and
`verify_audit()` checks the chain:

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent DoseAgent {
    function mg propose(Deidentified<Child> c) { return c.weight * 15 mg/kg because "15 mg/kg"; }
    constraint ceiling(mg dose) { require dose <= 1 g else "over 1 g"; }
}
var child = new Child(name: "Abena", weight: 16 kg);
var p = new DoseAgent().propose(child.deidentify());
signoff(p, by: "Nurse Akua");
administer(p);
audit_log();
echo verify_audit();
```

```output
ADMINISTERED 240 mg (signed off by Nurse Akua)
  #1 deidentify: object=Child, standard=HIPAA_SAFE_HARBOR, line=10  [6d5a1ec36b8a]
  #2 proposal: source=DoseAgent.propose, value=240 mg, status=pending_signoff, trace=15 mg/kg, line=10  [467a0e5237f0]
  #3 signoff: source=DoseAgent.propose, by=Nurse Akua, line=11  [03384187922a]
  #4 administer: source=DoseAgent.propose, value=240 mg, line=12  [61850165f24b]
true
```

Notice what isn't in the log: the child's name. The audit log is for accountability, and
it never holds patient identity.

## Dose schedules

Real dosing depends on what was already given. Inside a constraint, `doses_given` and
`total_given` look at the doses of this agent function given to this patient in a time
window. `wait(...)` moves the program's clock forward (chapter 12):

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg every 4 to 6 hours";
    }
    constraint schedule(mg dose, Deidentified<Child> c) {
        require doses_given(c, within: 4 hours) == 0 else "the last dose was less than 4 hours ago";
        require total_given(c, within: 24 hours) + dose <= c.weight * 60 mg/kg else "over 60 mg/kg in 24 hours";
    }
}

var child = new Child(name: "Abena", weight: 16 kg);
var helper = new FeverAgent();

for (int round = 1; round <= 6; round++) {
    var p = helper.propose(child.deidentify());
    if (p.status == "pending_signoff") {
        signoff(p, by: "Nurse Akua");
        administer(p);
        echo "{now()}: gave {p.value}";
    } else {
        echo "{now()}: not given ({p.violations})";
    }
    wait(3 hours);
}
```

```output
ADMINISTERED 240 mg (signed off by Nurse Akua)
0 hours: gave 240 mg
3 hours: not given ([schedule: the last dose was less than 4 hours ago])
ADMINISTERED 240 mg (signed off by Nurse Akua) at 6 hours
6 hours: gave 240 mg
9 hours: not given ([schedule: the last dose was less than 4 hours ago])
ADMINISTERED 240 mg (signed off by Nurse Akua) at 12 hours
12 hours: gave 240 mg
15 hours: not given ([schedule: the last dose was less than 4 hours ago])
```

## Specialists reviewing each other: review and panel

Hospitals don't rely on one opinion. Other agents can **review** a proposal before
anyone signs it. A review that objects puts the proposal into `conflict`, and a person
must resolve it:

```pulse
class Patient {
    confidential String name;
    kg weight;
    mmol/L potassium;
}

agent FluidAgent {
    function mL proposeBolus(Deidentified<Patient> p) {
        return p.weight * 20 mL/kg because "20 mL/kg bolus for shock";
    }
    constraint ceiling(mL v) { require v <= 2 L else "over 2 L"; }
}

agent RenalAgent {
    review potassium(mL v, Deidentified<Patient> p) {
        if (p.potassium > 5.5 mmol/L) { object "potassium is high: check the fluid choice"; }
    }
}

var pt = new Patient(name: "Kofi", weight: 60 kg, potassium: 6.1 mmol/L);
var prop = new FluidAgent().proposeBolus(pt.deidentify());
panel(prop, new RenalAgent());
echo prop.status;
echo prop.conflicts;

resolve(prop, by: "Dr Mensah", accept: true, note: "using 0.9% saline, potassium-free");
echo prop.status;
```

```output
conflict
[RenalAgent.potassium: potassium is high: check the fluid choice]
pending_signoff
```

## Consent

If a record has a field `consent: List<Text>`, an agent that uses AI checks it. Without
`"ai"` in the list, the model is never called and the proposal is blocked:

```pulse
class Child {
    confidential String name;
    kg weight;
    List<Text> consent = [];
}
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        var a = consult("Suggest a paracetamol dose for {c.weight}.", expect: mg);
        return a.value because a.reason;
    }
    constraint ceiling(mg dose) { require dose <= 1 g else "over 1 g"; }
}
var c = new Child(name: "Abena", weight: 16 kg, consent: ["treatment"]);
var p = new FeverAgent().propose(c.deidentify());
echo p.status;
echo p.violations;
```

```output
blocked
[consent: the patient has not consented to AI ("ai")]
```

## Reading notes with AI

`expect:` can be a class. The model fills in every field, and each value is checked like
typed data, with units and limits. This turns a messy note into structured, checked data:

<!-- answers: [{"value": {"fever_days": 3, "max_temp": {"value": 39.4, "unit": "degC"}, "rash": false, "neck_stiffness": true}, "reason": "from the note"}] -->
```pulse
class Findings {
    int fever_days;
    degC max_temp limit 30 degC .. 45 degC;
    bool rash;
    bool neck_stiffness;
}

agent NoteReader {
    function Findings read(String note) {
        var a = consult("Read this triage note: {note}", expect: Findings);
        return a.value because a.reason;
    }
    constraint plausible(Findings f) {
        require f.fever_days <= 60 else "fever for more than 60 days: check the note";
    }
}

String note = redact("Kojo Asare, fever for 3 days, max 39.4C, stiff neck, no rash.");
var p = new NoteReader().read(note);
echo p.value;
```

```output
Findings(fever_days: 3, max_temp: 39.4 degC, rash: false, neck_stiffness: true)
```

## A ready-made agent: data standardization

The `standardize` library (chapter 20) has an agent for clinical trial data. Site data is
messy: "Female", "14/03/2024", "BP systolic", "pulse ox reading". Its rules turn most values
into CDISC terms. For a value the rules can't map, `StandardizationAgent` asks the AI model,
and the same cage applies: the model sees only the raw value, gives a reason, its answer is
**blocked unless it is in the CDISC codelist**, and a data manager signs it off:

<!-- run: no -->
```pulse
import standardize;

var helper = new StandardizationAgent();
var p = helper.propose_term("pulse ox reading", "VSTESTCD");
echo p.value;        // OXYSAT, with the model's reason in p.trace
echo p.status;       // pending_signoff (an answer like SATS would be blocked)
signoff(p, by: "Data manager K. Mensah");
```

`examples/clinical-trial/trial_pipeline.pulse` uses it in a whole trial, from the eCRF to
SDTM files.

## Try it

1. Change the fever agent's constraint to `dose <= 200 mg` and see the proposal blocked.
2. Add `signoff by "Doctor"` and try to sign off as a Nurse.
3. Write an `answers.json` with a reason missing and see the `ModelError`.

Next: [16. Asking people](16-asking-people.md)
