# Asking people

Four functions put a question to the person running the program. In the terminal they ask
one question at a time; under `pulse app` the same calls become web forms and buttons. None of
them can be used inside an agent (`SafetyCage`): agents advise, people decide.

| Function | Asks the person to | Returns |
| :--- | :--- | :--- |
| [`form`](#form) | fill in a new record | an object |
| [`choose`](#choose) | pick one option | `Text` |
| [`pick`](#pick) | pick one record from a list | an object |
| [`confirm`](#confirm) | approve or reject an agent's proposal | `Bool` |

When there is no more input (for example, input piped from a file has ended), each of them
stops with a catchable `DataError`.

---

## form

```text
form(Class) -> Class
```

Asks for each field of the class in turn and builds a checked object. A bare number is read in
the field's unit; a value with another unit of the same kind is converted. If an answer is
impossible (outside a `limit`, or unreadable), the problem is explained and the form is asked
again. Fields with defaults
can be left empty.

**Errors**

- `TypeError` (before running): the argument is not a class.
- `SafetyCage` (before running): used inside an agent.

<!-- input: Ama Owusu | 4 | 160 kg | 39.1 | Ama Owusu | 4 | 16 kg | 39.1 -->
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
  weight (kg): 160 kg
  temperature (degC): 39.1
  form Child: Child.weight = 160 kg is outside the allowed range 2 kg .. 80 kg. Please try again.
Enter a new Child:
  name: Ama Owusu
  age: 4
  weight (kg): 16 kg
  temperature (degC): 39.1
Saved: age 4, 16 kg, 39.1 degC
```

## choose

```text
choose(question: Text, options: List<Text>) -> Text
```

Shows the question and numbered options, and returns the chosen option's text.

**Errors**

- `TypeError` (before running): wrong arguments.
- `PHILeak` (before running): the question or options contain confidential data.
- `DataError` (catchable): `options` is empty, or the answer is not one of the options.

<!-- input: 2 -->
```pulse
String task = choose("What would you like to do?", ["Admit", "Record vital signs", "Discharge"]);
echo "You chose: {task}";
```

```output
What would you like to do?
  1. Admit
  2. Record vital signs
  3. Discharge
  Number: 2
You chose: Record vital signs
```

## pick

```text
pick(records: List<Class>, show: Text, question: Text = "Choose one") -> Class
```

Shows one field of each record and returns the chosen record. The field may be confidential,
such as the name, because that is how staff find the right patient; every pick is recorded in
the audit log as a view of that record, with who made it.

**Parameters**

- `records` (*List of objects*): the records to choose from.
- `show` (*Text*, named): the name of the field to show.
- `question` (*Text*, named, optional): the question shown above the list.

**Errors**

- `TypeError` (before running): `show` is not a field of the class.
- `DataError` (catchable): the list is empty, or the answer is not one of the options.

<!-- input: 2 -->
```pulse
class Child {
    confidential String name;
    int age;
}
List<Child> ward = [new Child(name: "Ama Owusu", age: 4), new Child(name: "Kojo Asare", age: 2)];
Child chosen = pick(ward, show: "name", question: "Which child?");
echo "Chosen child is {chosen.age} years old";
```

```output
Which child?
  1. Ama Owusu
  2. Kojo Asare
  Number: 2
Chosen child is 2 years old
```

## confirm

```text
confirm(p: Proposal, role: Text = "") -> Bool
```

Shows a pending proposal with its reason and asks the person to approve it. Approving signs it
off in their name (the signed-in user, from `--user`/`--role` or `--staff`) and returns `true`.
A blocked proposal is never shown: `confirm` returns `false` at once.

**Errors**

- `SafetyCage` (before running): the argument is not a proposal, or `confirm` is used inside
  an agent.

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
