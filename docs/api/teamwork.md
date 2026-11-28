# Departments, events and alerts

Referrals and handovers between departments, and alerts raised by event handlers. How
`department`, `on` and `emit` are declared is in the language reference:
[Declarations](../reference/declarations.md#departments). The tutorial is
[18. Departments and events](../guide/18-departments-and-events.md).

| Function | Summary |
| :--- | :--- |
| [`refer`](#refer-and-handover) | send a patient to another department |
| [`handover`](#refer-and-handover) | pass responsibility for a patient |
| [`inbox`](#inbox) | the open and accepted referrals of a department |
| [`accept`, `decline`, `complete`](#accept-decline-and-complete) | act on a referral |
| [`responsible`](#responsible) | the department now responsible for a patient |
| [`alert`](#alert) | raise an alert |
| [`clear_alert`](#clear_alert) | clear an alert so it can fire again |
| [`alerts`](#alerts) | the alerts raised so far |

---

## Referral

`refer` and `handover` create a `Referral` record:

| Field | Type | Meaning |
| :--- | :--- | :--- |
| `patient` | `Text` | the patient's record id (never the name) |
| `kind` | `Text` | `"referral"` or `"handover"` |
| `from`, `to` | `Text` | department names |
| `reason` | `Text` | the reason or handover note |
| `status` | `Text` | `"open"`, `"accepted"`, `"declined"` or `"done"` |
| `sent_by`, `handled_by` | `Text` | who sent it and who acted on it |
| `note` | `Text` | the note given to `accept`, `decline` or `complete` |
| `sent` | `Date` | when it was sent |

With `records()` open, referrals are saved, so each department can work through its inbox in
its own program.

## refer and handover

```text
refer(patient, to: Department, reason: Text, from: Department = <signed-in user's department>) -> Referral
handover(patient, to: Department, note: Text, from: Department = <signed-in user's department>) -> Referral
```

**Errors**

- `PHILeak` (before running): the reason or note contains confidential data.
- `NameError` (before running): an unknown department.
- `DataError` (catchable): with `records()` open, the patient has not been saved yet.

## inbox

```text
inbox(dept: Department) -> List<Referral>
```

The referrals and handovers sent to `dept` that are `open` or `accepted`.

## accept, decline and complete

```text
accept(r: Referral, note: Text = "") -> None
decline(r: Referral, note: Text) -> None
complete(r: Referral, note: Text) -> None
```

`decline` and `complete` need a `note` saying why or what was done.

`accept` and `decline` act on an `open` referral; `complete` on an `accepted` one. When someone
is signed in, only staff with one of the receiving department's roles may act.

**Errors**

- `SafetyCage`: the signed-in person's role is not one of the department's staff roles.
- `TypeError` (before running): the argument is not a `Referral`, or `decline`/`complete`
  without `note:`.
- `DataError` (catchable): the referral is not in the right status (for example, `complete`
  before `accept`).

## responsible

```text
responsible(patient) -> Text
```

The department of the latest accepted handover for the patient, or `""` if there is none.

**Example** for referrals and handovers:

```pulse
class Child {
    confidential String name;
    int age;
}
department Emergency   { staff "Nurse", "Doctor"; }
department Paediatrics { staff "Doctor"; }
department Ward3       { staff "Nurse"; }

records("hospital.db");
var kojo = new Child(name: "Kojo Asare", age: 2);
save(kojo);

refer(kojo, to: Paediatrics, reason: "possible sepsis, lactate 4.1", from: Emergency);
foreach (inbox(Paediatrics) as $r) {
    echo "{r.kind} {r.from} -> {r.to}: {r.reason} [{r.status}]";
    accept(r, note: "seen in resus");
    complete(r, note: "admitted");
    echo r.status;
}

echo "responsible: [" + responsible(kojo) + "]";
handover(kojo, to: Ward3, note: "recheck lactate in 2 hours", from: Paediatrics);
foreach (inbox(Ward3) as $r) { accept(r); }
echo "responsible: " + responsible(kojo);
```

```output
referral Emergency -> Paediatrics: possible sepsis, lactate 4.1 [open]
done
responsible: []
responsible: Ward3
```

---

## alert

```text
alert(message: Text, level: Text, key: Text = "") -> None
```

Raises an alert: prints `ALERT [level] message` and records it in the audit log. An alert with
a `key` is not raised again while an alert with the same key is still active, which prevents
alarm fatigue.

**Parameters**

- `message` (*Text*): what is wrong. It must not contain confidential data.
- `level` (*Text*, named): `"info"`, `"warning"`, `"urgent"` or `"critical"`.
- `key` (*Text*, named, optional): a name for the problem, such as `"spo2"`.

**Errors**

- `TypeError` (before running): `level:` missing, or an unknown level.
- `PHILeak` (before running): the message contains confidential data.

## clear_alert

```text
clear_alert(key: Text) -> None
```

Clears the active alert with that key, once someone has dealt with it, so it can fire again.

## alerts

```text
alerts() -> List<Alert>
```

Every alert raised in this run, oldest first, including cleared ones. Each `Alert` has
`message`, `level`, `key`, `status` (`"active"` or `"cleared"`) and `at_hours` (the program
clock when it was raised). Filter on `status` for the active ones.

**Example**

```pulse
class Reading {
    percent spo2;
}
on reading(Reading r) when r.spo2 < 92 percent {
    alert("SpO2 {r.spo2}: start oxygen", level: "critical", key: "spo2");
}
emit reading(new Reading(spo2: 90 percent));
emit reading(new Reading(spo2: 89 percent));
echo alerts().count(a -> a.status == "active");
clear_alert("spo2");
echo alerts().count(a -> a.status == "active");
emit reading(new Reading(spo2: 88 percent));
foreach (alerts() as $a) { echo "{a.key} {a.level} {a.status}"; }
```

```output
ALERT [critical] SpO2 90 percent: start oxygen
1
0
ALERT [critical] SpO2 88 percent: start oxygen
spo2 critical cleared
spo2 critical active
```
