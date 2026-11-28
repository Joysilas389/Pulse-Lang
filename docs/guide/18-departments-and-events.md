# 18. Departments and events

A hospital is many teams working together. Patients are referred from Emergency to
Paediatrics, handed over from one ward to another, and watched by monitors that raise
alarms. Pulse has words for all of this.

## Departments

A `department` names the staff roles who act for it and the agents that work in it:

```pulse
agent TriageAgent {
    function int propose(int score) { return score because "triage score"; }
    constraint range(int s) { require s >= 0 else "negative score"; }
}

department Emergency   { staff "Nurse", "Doctor"; agents TriageAgent; }
department Paediatrics { staff "Doctor", "Consultant"; }
department Ward3       { staff "Nurse"; }

echo Paediatrics;
switch (Department.Emergency) {
    case Emergency -> echo "front door";
    case Paediatrics -> echo "children";
    case Ward3 -> echo "inpatients";
}
```

```output
Paediatrics
front door
```

Department names are values of the built-in enum `Department`, so a misspelt department
is a `NameError` and a `switch` must cover every department, just like any enum.

## Referrals

`refer` sends a patient to another department with a reason. The receiving department
sees it in its `inbox`, and `accept`, `decline` or `complete` it:

```pulse
class Child {
    confidential String name;
    int age;
}
department Emergency   { staff "Nurse", "Doctor"; }
department Paediatrics { staff "Doctor"; }

records("hospital.db");
var kojo = new Child(name: "Kojo Asare", age: 2);
save(kojo);

refer(kojo, to: Paediatrics, reason: "possible sepsis, lactate 4.1", from: Emergency);

foreach (inbox(Paediatrics) as $r) {
    echo "{r.from} -> {r.to}: {r.reason} [{r.status}]";
    accept(r);
    echo "now {r.status}";
}
```

```output
Emergency -> Paediatrics: possible sepsis, lactate 4.1 [open]
now accepted
```

The referral holds the patient's record **id**, never the name, and a reason that
contains confidential data doesn't compile. Referrals are saved records, so each
department can work through its inbox in its own program or app. When someone is signed
in, only staff with one of the department's roles may accept.

## Handovers

`handover` passes responsibility for a patient to another department. Once it's
accepted, `responsible(patient)` says who is responsible now:

```pulse
class Child {
    confidential String name;
    int age;
}
department Paediatrics { staff "Doctor"; }
department Ward3       { staff "Nurse"; }

records("hospital.db");
Child kojo = find(Child).first();
handover(kojo, to: Ward3, note: "recheck lactate in 2 hours", from: Paediatrics);
foreach (inbox(Ward3) as $r) { accept(r); }
echo responsible(kojo);
```

```output
Ward3
```

## Events and alerts

An **event** is something that happens, such as a new set of vital signs. **Handlers**,
written with `on`, react to it. `emit` announces the event, and every handler whose
`when` condition is true runs:

```pulse
class Reading {
    percent spo2;
    bpm heartRate;
}

on reading(Reading r) when r.spo2 < 92 percent {
    alert("SpO2 {r.spo2}: start oxygen", level: "critical", key: "spo2");
}
on reading(Reading r) when r.heartRate > 160 bpm {
    alert("Heart rate {r.heartRate}", level: "urgent", key: "hr");
}

emit reading(new Reading(spo2: 96 percent, heartRate: 130 bpm));
emit reading(new Reading(spo2: 90 percent, heartRate: 150 bpm));
emit reading(new Reading(spo2: 89 percent, heartRate: 165 bpm));
emit reading(new Reading(spo2: 88 percent, heartRate: 140 bpm));

echo alerts().length;
```

```output
ALERT [critical] SpO2 90 percent: start oxygen
ALERT [urgent] Heart rate 165 bpm
2
```

Look at what happened to the SpO2 alarm: it fired on the second reading, but not on the
third or fourth, even though the saturation stayed low. An alert with a `key` isn't
raised again while it is still active. Repeated alarms for the same problem cause **alarm
fatigue**, and staff start ignoring them. `clear_alert("spo2")` clears it, once someone
has dealt with it, so it can fire again.

Alert levels are `info`, `warning`, `urgent` and `critical`. Alert messages can't contain
confidential data.

## Trends: the readings before

A handler can also receive the earlier values of its event (oldest first, up to 100),
which is what you need for trends:

```pulse
class Reading {
    degC temperature;
}

on obs(Reading r, List<Reading> before) when before.length >= 2 {
    var rising = before[before.length - 2].temperature < before[before.length - 1].temperature
                 && before[before.length - 1].temperature < r.temperature;
    if (rising) {
        alert("Temperature rising over three readings: {r.temperature}", level: "warning");
    }
}

foreach ([37.2 degC, 37.9 degC, 38.4 degC, 39.1 degC] as $t) {
    emit obs(new Reading(temperature: t));
}
```

```output
ALERT [warning] Temperature rising over three readings: 38.4 degC
ALERT [warning] Temperature rising over three readings: 39.1 degC
```

Handlers run one at a time, in the order written, which keeps clinical logic
predictable. Live data from monitors can arrive through an `api function` that emits
events (chapter 21).

## Try it

1. Add a department `Maternity` and refer a patient there.
2. Write a handler that alerts when the respiratory rate is over 40 breaths/min.
3. Clear an alert with `clear_alert` and show that it fires again.

Next: [19. Testing and documentation](19-testing.md)
