# 16. Asking people

Clinical programs need people: a nurse types in a new arrival, a doctor approves a
dose, a clerk picks a patient from a list. Pulse has four built-ins for this. In the
terminal they ask questions one by one; with `pulse app` the same program becomes a web
page with forms and buttons.

| Built-in | Asks the person to |
| :--- | :--- |
| `form(Class)` | fill in a new record |
| `choose(question, options)` | pick one option |
| `pick(records, show: "field")` | pick one record from a list |
| `confirm(proposal, role: "...")` | approve or reject an AI proposal |

None of them can be used inside an agent: agents advise, people decide.

## form: typing in a record

`form(Child)` asks for each field in turn and checks every answer, exactly like data from
a file: units are converted and limits apply.

<!-- input: Ama Owusu | 4 | 16 kg | 39.1 -->
```pulse
class Child {
    confidential String name;
    int age limit 0 .. 18;
    kg weight limit 2 kg .. 80 kg;
    degC temperature;
}

var c = form(Child);
echo "Saved: age {c.age}, {c.weight}, {c.temperature}";
```

```output
Enter a new Child:
  name: Ama Owusu
  age: 4
  weight (kg): 16 kg
  temperature (degC): 39.1
Saved: age 4, 16 kg, 39.1 degC
```

The person typed `16 kg` and `39.1`. A bare number is read in the field's own unit, so
`39.1` became `39.1 degC`. If they type something impossible, such as `160 kg`, they're
told and asked again.

## choose: one option from a list

<!-- input: 2 -->
```pulse
String task = choose("What would you like to do?", ["Admit a child", "Record vital signs", "Discharge"]);
echo "You chose: {task}";
```

```output
What would you like to do?
  1. Admit a child
  2. Record vital signs
  3. Discharge
  Number: 2
You chose: Record vital signs
```

## pick: one record from a list

`pick` shows one field of each record and gives back the chosen record. It may show a
confidential field such as the name, because that's how staff find the right patient;
every pick is written to the audit log as a *view* of that record, with who did it.

<!-- input: 2 -->
```pulse
class Child {
    confidential String name;
    int age;
}
List<Child> ward = [new Child(name: "Ama Owusu", age: 4), new Child(name: "Kojo Asare", age: 2)];
Child chosen = pick(ward, show: "name");
echo "Chosen child is {chosen.age} years old";
```

```output
Choose one
  1. Ama Owusu
  2. Kojo Asare
  Number: 2
Chosen child is 2 years old
```

## confirm: a person approves an AI proposal

`confirm` shows a pending proposal with its reason and asks the person to approve or
reject it. Approving signs it off in their name:

<!-- args: --user Akua --role Nurse -->
<!-- input: y -->
```pulse
class Child {
    confidential String name;
    kg weight;
}
agent FeverAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg per dose";
    }
    constraint ceiling(mg dose) { require dose <= 1 g else "over 1 g"; }
    signoff by "Nurse", "Doctor"
}

var p = new FeverAgent().propose(new Child(name: "Ama", weight: 16 kg).deidentify());
if (confirm(p, role: "Nurse")) {
    administer(p);
} else {
    echo "Not given";
}
```

```output
Nurse, please review: Proposal(240 mg, status: pending_signoff, because: "15 mg/kg per dose")
  Approve? [yes/no]: y
ADMINISTERED 240 mg (signed off by Akua (Nurse))
```

`--user Akua --role Nurse` told Pulse who is running the program. A blocked proposal is
never shown: `confirm` answers `false` straight away.

## The same program as a web app

`pulse app` turns these questions into a web page, with a sign-in screen when you give
it a staff list:

```sh
pulse app examples/ehr/ward.pulse --staff examples/ehr/staff.csv --mock examples/ehr/answers.json
```

Open `http://127.0.0.1:8000` and sign in (in that example: Akua Mensah, PIN 1234). Forms
become web forms, `choose` and `pick` become buttons, and `confirm` becomes Approve and
Reject buttons. The pages use [Bootstrap 5](https://getbootstrap.com/), which comes
inside Pulse, so they look right on a phone and work without the internet. Units sit beside
their boxes, confidential fields are marked *private*, and the output appears at the top
of the page. The staff file is a CSV with the columns `name`, `role` and `pin` (or
`pin_sha256`, so the PINs themselves aren't stored).

## Try it

1. Make a `form` for an adult with a blood pressure, and print the systolic value.
2. Use `choose` to ask which ward, then print the free beds for that ward from a map.
3. Change the `confirm` example so the person rejects the proposal.

Next: [17. Saved records](17-records.md)
