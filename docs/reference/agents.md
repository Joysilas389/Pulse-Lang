# Agents and the safety cage

An **agent** proposes clinical actions; it never acts. Everything it returns is a `Proposal`
that must pass the agent's own rules (**constraints**), optionally other agents' **reviews**,
and a clinician's **sign-off** before it can be **administered**. The checker enforces this
before the program runs, so an unguarded AI suggestion can't be written.

The functions used with agents (`consult`, `signoff`, `administer`, `panel`, `resolve`,
`doses_given`, ...) are in the built-in reference: [Agents, AI and the safety cage](../api/agents.md).

## Declaring an agent

```text
agent Name [implements Protocol, ...] {
    signoff by "Role", "Role";                          (optional)

    function ReturnType name(Deidentified<C> param, ...) {
        ...
        return value because "reason";
    }

    constraint name(ReturnType value[, extra params]) {
        require condition else "message";
    }

    review name(ReturnType value[, extra params]) {
        if (condition) { object "message"; }
    }
}
```

An agent is created with `new Name()` and its functions are called like methods.

```pulse
class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
}

agent DoseAgent {
    signoff by "Nurse", "Doctor";

    function mg proposeParacetamol(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg per dose";
    }

    constraint ceiling(mg dose, Deidentified<Child> c) {
        require dose <= 1 g else "more than 1 g in one dose";
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg";
    }
}

var child = new Child(name: "Abena", weight: 16 kg);
var p = new DoseAgent().proposeParacetamol(child.deidentify());
echo p;
signoff(p, by: "Akua", role: "Nurse");
administer(p);
```

```output
Proposal(240 mg, status: pending_signoff, because: "15 mg/kg per dose")
ADMINISTERED 240 mg (signed off by Akua (Nurse))
```

## Agent functions

Rules checked before the program runs:

1. An agent function must declare a return type `T`. Calling it gives a `Proposal<T>`.
2. Its parameters may not be a class with `confidential` fields: use `Deidentified<C>`.
   Arguments may not carry confidential data (`PHILeak`).
3. Every `return` must have `because "reason"` (`Explainability`). The reason may not contain
   confidential data.
4. For every function returning `T`, at least one `constraint` must accept a `T`
   (`SafetyCage`).
5. Agents can't write files, refer patients, ask people, emit events, use
   random numbers, call the web or move the clock: they advise; people and the program act.
6. An agent function may call another agent's function and read its proposal's `value`,
   `status` and `trace`; the result still has to pass the calling agent's own constraints.

## Constraints

```text
constraint name(T value[, Type extra, ...]) { require ... else "..."; ... }
```

- The first parameter is the proposed value. A constraint guards every function of the agent
  that returns that type.
- **Extra parameters** bind to the agent function's inputs: each binds to the first input of a
  compatible type, so a constraint can check the proposal against the patient it is for. A
  constraint applies only when all its extra parameters can be bound. Extra parameters may not
  be raw confidential types.
- A constraint has at least one `require` and can't `return`.
- After a function returns, **every** matching constraint runs and every failing `require` is
  collected. If any fail, the proposal is `blocked` and `.violations` lists them as
  `constraint: message`. Otherwise it is `pending_signoff`.
- Inside constraints, `doses_given(patient, within:)` and `total_given(patient, within:)` read
  the dose history (see [dose history](../api/agents.md#doses_given-and-total_given)).

```pulse
class Child {
    confidential String name;
    kg weight;
}
agent DoseAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 40 mg/kg because "a mistaken dose";
    }
    constraint ceiling(mg dose) {
        require dose <= 1 g else "more than 1 g in one dose";
    }
    constraint perKg(mg dose, Deidentified<Child> c) {
        require dose <= c.weight * 15 mg/kg else "more than 15 mg/kg";
    }
}
var p = new DoseAgent().propose(new Child(name: "Kojo", weight: 30 kg).deidentify());
echo p.status;
echo p.violations;
```

```output
blocked
[ceiling: more than 1 g in one dose, perKg: more than 15 mg/kg]
```

## signoff by

`signoff by "Role", ...;` inside an agent means its proposals can only be signed off by
someone with one of those roles. `signoff(p, by: "name")` without `role:` is then refused
before running, and with sign-in, the signed-in person's role must be one of them.

## Reviews

```text
review name(T value[, Type extra, ...]) { ... object "reason"; ... }
```

Reviews let other agents examine a proposal before anyone signs it.
[`panel(proposal, reviewer, ...)`](../api/agents.md#panel) runs each reviewer's matching
reviews.

- Like a constraint, the first parameter is the proposed value and extra parameters bind to the
  proposing function's inputs.
- `object "reason"` records an objection; a failing `require` inside a review also counts. A
  review must contain at least one `object`. Reviews may use `consult()`.
- Any objection puts the proposal into `conflict`; only
  [`resolve`](../api/agents.md#resolve) can settle it.
- A proposal already blocked by its own constraints is not sent for review.

## Consulting an AI model

Inside an agent function (or review), `consult(prompt, expect: Type)` asks an AI model. Its
answer has `.value` and `.reason`, and must be returned with `because`, so it always passes
through the constraints and sign-off. Full details: [`consult`](../api/agents.md#consult).

## Proposal statuses

```text
blocked           a constraint failed; can never be signed off
conflict          a review objected; resolve() it
rejected          resolve(..., accept: false); can never be signed off
pending_signoff   ready for a clinician
approved          signed off; can be administered once
administered      given
```

Proposals, constraint results, reviews, sign-offs and administrations are all recorded in the
[audit log](../api/privacy.md#audit_log).
