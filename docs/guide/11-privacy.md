# 11. Patient privacy

Patient information that identifies a person, such as a name, phone number, address,
record number or date of birth, is called **PHI** (protected health information). Laws
such as Ghana's Data Protection Act, GDPR in Europe and HIPAA in the USA say it must be
protected. In most languages, protecting it is something you have to *remember* to do.
In Pulse, a program that could leak it doesn't run.

## confidential

Mark identifying fields `confidential`:

```pulse
class Patient {
    confidential String name;
    confidential String phone;
    int age;
    kg weight;
}

var p = new Patient(name: "Ama Owusu", phone: "0244123456", age: 4, weight: 16 kg);
echo "Age {p.age}, weight {p.weight}";     // fine: not identifying
```

```output
Age 4, weight 16 kg
```

The age and weight can be shown. The name and phone can't reach any **output**: the
screen, a file, a log, an alert, a web request or an AI model. Pulse follows the data
wherever it goes, through variables, text, lists and functions:

```pulse
class Patient {
    confidential String name;
    int age;
}
var p = new Patient(name: "Ama Owusu", age: 4);

String label = "Patient " + p.name;      // label now holds confidential data
List<Text> names = [p.name];

function String greet(String who) { return "Hello " + who; }

echo label;
echo names;
echo greet(p.name);
write_text("names.txt", p.name);
log("seen " + p.name, level: "info");
```

```output
example.pulse:12:6: error [PHILeak] confidential data reaches print()
     12 | echo label;
        |      ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak
example.pulse:13:6: error [PHILeak] confidential data reaches print()
     13 | echo names;
        |      ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak
example.pulse:14:11: error [PHILeak] confidential data reaches print()
     14 | echo greet(p.name);
        |           ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak
example.pulse:15:27: error [PHILeak] confidential data reaches write_text()
     15 | write_text("names.txt", p.name);
        |                           ^
        = hint: de-identify it first: a file is an output, like print()
example.pulse:16:13: error [PHILeak] confidential data reaches log()
     16 | log("seen " + p.name, level: "info");
        |             ^
        = hint: logs are read by IT staff; log ids or counts, not patient details

verification failed: 5 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

Every leak is found, on every line, before anything runs. This tracking is called
**taint analysis**: confidential data "taints" everything made from it.

## Hidden leaks through decisions

A leak can be sneaky. This program never prints a name, but whether it prints reveals
something confidential:

```pulse
class Patient {
    confidential bool hivPositive;
    int age;
}
var p = new Patient(hivPositive: true, age: 30);

if (p.hivPositive) {
    echo "Refer to the ART clinic";
}
```

```output
example.pulse:8:5: error [PHILeak] print() inside a branch that depends on confidential data
      8 |     echo "Refer to the ART clinic";
        |     ^
        = hint: this is an implicit flow: the output reveals the confidential condition

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

Anyone who sees that line on the screen learns the patient's status. Pulse calls this an
**implicit flow** and treats it like a direct leak.

## Keeping the data, using it safely

Confidential data can be *used* inside the program: compared, stored in other
confidential fields, saved to the patient's record (chapter 17), shown to staff with
`pick` (chapter 16). It just can't *leave*. When you need to share or analyse data,
remove the identity first.

### De-identify

`.deidentify()` makes a copy of an object without its confidential fields. Its type is
`Deidentified<Patient>`:

```pulse
class Patient {
    confidential String name;
    int age;
    kg weight;
}
var p = new Patient(name: "Ama Owusu", age: 4, weight: 16 kg);

var safe = p.deidentify();
echo safe;
echo "Age {safe.age}, weight {safe.weight}";
```

```output
Deidentified<Patient>(age: 4, weight: 16 kg)
Age 4, weight 16 kg
```

Reading a removed field from the copy is an error, so nobody can get the name back:

```pulse
class Patient {
    confidential String name;
    int age;
}
var safe = new Patient(name: "Ama Owusu", age: 4).deidentify();
echo safe.name;
```

```output
example.pulse:6:11: error [PHILeak] 'name' is confidential and was removed by deidentify()
      6 | echo safe.name;
        |           ^

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

Every de-identification is recorded in the audit log. AI agents (chapter 15) only ever
receive de-identified data.

### Pseudonymise

Sometimes you need to tell patients apart without knowing who they are, for example to
count visits per patient in research. `pseudonymize(...)` turns a value into a code. The
same input always gives the same code, but the code can't be turned back into the name:

```pulse
class Patient {
    confidential String mrn;
    int age;
}
var a = new Patient(mrn: "KBTH-001234", age: 4);
var b = new Patient(mrn: "KBTH-001234", age: 4);
var c = new Patient(mrn: "KBTH-009999", age: 7);

echo pseudonymize(a.mrn) == pseudonymize(b.mrn);
echo pseudonymize(a.mrn) == pseudonymize(c.mrn);
echo pseudonymize(a.mrn).length;
```

```output
true
false
15
```

The code is made with a secret key (a keyed hash, HMAC-SHA256). Set your own key in the
environment variable `PULSE_PSEUDONYM_KEY` so that nobody can rebuild the codes by trying
names.

### Redact free text

Clinical notes are free text and may contain names and phone numbers anywhere.
`redact(...)` removes them (chapter 14 covers it in detail):

```pulse
String note = "Mrs. Ama Owusu (0244123456) seen on 2026-11-28, fever 3 days.";
echo redact(note);
```

```output
[NAME] ([PHONE]) seen on [DATE], fever 3 days.
```

### Release one result: declassify

Some data is confidential even though it doesn't name anyone. A genotype is the clearest
case: it identifies a person and says something about their family's health. Mark it
`confidential` too. Everything worked out from it is then confidential as well, including
the prescribing advice, so even the advice can't be printed.

`declassify(result, reason: "...")` releases **one result** for a stated purpose. It
compiles only for a result worked out from confidential data, never for the data itself:

```pulse
class Patient {
    confidential String name;
    confidential String cyp2b6;
}
class Advice {
    drug: Text;
    advice: Text;
}
function Advice efavirenz(Text genotype) {
    return Advice(drug: "efavirenz", advice: genotype == "*6/*6" ? "start at 400 mg a day" : "standard 600 mg a day");
}

var kofi = new Patient(name: "Kofi Mensah", cyp2b6: "*6/*6");
Advice a = declassify(efavirenz(kofi.cyp2b6), reason: "efavirenz dose for the prescriber");
echo a.advice;
```

```output
start at 400 mg a day
```

These don't compile:

```pulse
class Patient {
    confidential String cyp2b6;
}
var kofi = new Patient(cyp2b6: "*6/*6");
Text g = kofi.cyp2b6;
echo declassify(kofi.cyp2b6, reason: "curious");   // the genotype itself
echo declassify(g, reason: "curious");             // the genotype in a variable
echo declassify(kofi, reason: "curious");          // a record with confidential fields
```

```output
example.pulse:6:22: error [PHILeak] declassify() can't release the confidential value 'cyp2b6' itself
      6 | echo declassify(kofi.cyp2b6, reason: "curious");   // the genotype itself
        |                      ^
        = hint: declassify a result worked out from it, e.g. declassify(advice_for(drug, panel), reason: ...)
example.pulse:7:17: error [PHILeak] declassify() can't release the confidential value 'g' itself
      7 | echo declassify(g, reason: "curious");             // the genotype in a variable
        |                 ^
        = hint: declassify a result worked out from it, e.g. declassify(advice_for(drug, panel), reason: ...)
example.pulse:8:17: error [PHILeak] declassify() can't release Patient: it has confidential fields
      8 | echo declassify(kofi, reason: "curious");          // a record with confidential fields
        |                 ^
        = hint: declassify one result, or use .deidentify() for the whole record

verification failed: 3 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

The reason must be written in the program, and every `declassify` is listed by
`pulse audit file.pulse`, together with the confidential fields, the AI agents and their
constraints, and a SHA-256 of every installed library. A reviewer can read that one report
instead of the whole program.

## Who may see what

Inside an organisation, some staff may see names. Pulse handles this with sign-in and
roles rather than by turning checks off:

- `pick(patients, show: "name")` lets signed-in staff choose a patient by name, and
  records who looked (chapter 16).
- An `api function` that returns confidential data must name the roles allowed to call
  it (chapter 21).
- `consent: List<Text>` on a record lists what the patient agreed to, such as `"ai"` or
  `"research"`, and Pulse respects it (chapter 15).
- Saved records can be encrypted (chapter 17).

## Try it

1. Add a `confidential String address` to a class and try to print it.
2. Make a de-identified copy and print it instead.
3. Use `pseudonymize` to count how many different patients are in a list of visits.

Next: [12. Dates and clinical codes](12-dates-and-codes.md)
