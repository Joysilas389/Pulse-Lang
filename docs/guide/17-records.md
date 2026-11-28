# 17. Saved records

Until now, everything a program knew disappeared when it finished. Real clinical
systems remember patients between visits. Pulse saves records in a database with one
line, and keeps every version, every dose and the audit log with them.

## records, save and find

`records("file.db")` opens a record file next to your program, creating it the first
time. `save(object)` stores an object, and `find(Class)` gets them all back:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}

records("ward.db");
var ama = new Child(name: "Ama Owusu", age: 4, weight: 16 kg);
var kojo = new Child(name: "Kojo Asare", age: 2, weight: 12 kg);
save(ama);
save(kojo);
echo id_of(ama);
echo id_of(kojo);
echo find(Child).length;
```

```output
Child/1
Child/2
2
```

Each saved object gets an **id** such as `Child/1`. Ids aren't confidential, so they can
be printed, logged and used to link records together.

Now run a *different* program in the same folder. The children are still there:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}

records("ward.db");
foreach (find(Child) as $c) {
    echo "{id_of(c)}: age {c.age}, {c.weight}";
}
```

```output
Child/1: age 4, 16 kg
Child/2: age 2, 12 kg
```

## Every version is kept

Saving an object again stores a new **version** and keeps the old one. Nothing is ever
overwritten, which is what medical records law expects. `versions_of` lists them:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}

records("ward.db");
Child ama = find(Child).first();
ama.weight = 16.6 kg;
save(ama);

foreach (versions_of(ama) as $v) {
    echo v.replace_all("[0-9]{4}-[0-9T:+-]+", "(time)");
}
```

```output
version 1, (time)
version 2, (time)
```

Each line says the version, when it was saved and, when someone is signed in, by whom.
(The `replace_all` hides the exact times so this guide's output doesn't change every
day.)

## One run is one transaction

If a program stops with an error halfway, **nothing it saved is kept**. You never end up
with half a ward round in the database:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
}

records("ward.db");
save(new Child(name: "Esi Boateng", age: 7, weight: 21 kg));
echo "saved Esi";
Child ama = find(Child).first();
ama.weight = ama.weight * 10;      // a slip: stops the program here
save(ama);
```

```output
saved Esi
example.pulse:11:1: runtime error [PhysiologicalLimit] Child.weight = 166 kg is outside the allowed range 2 kg .. 80 kg
     11 | ama.weight = ama.weight * 10;      // a slip: stops the program here
        | ^
```

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}
records("ward.db");
echo find(Child).length;     // still 2: Esi was not kept
```

```output
2
```

## Linking records

Records point to each other by id, the way hospital systems link tables. A vital-signs
record holds the id of its patient:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}
class Vitals {
    String patient;           // the id of a Child
    degC temperature;
    bpm heartRate;
}

records("ward.db");
Child ama = find(Child).first();
save(new Vitals(patient: id_of(ama), temperature: 38.9 degC, heartRate: 140 bpm));
save(new Vitals(patient: id_of(ama), temperature: 37.8 degC, heartRate: 118 bpm));

List<Vitals> hers = find(Vitals).filter(v -> v.patient == id_of(ama));
foreach ($hers as $v) {
    echo "{v.temperature}, {v.heartRate}";
}
Child again = find_by_id(Child, hers.first().patient);
echo again.age;
```

```output
38.9 degC, 140 bpm
37.8 degC, 118 bpm
4
```

Doses given with `administer` are saved too, so the dose-schedule rules from chapter 15
also see doses given in earlier runs, and `given_doses(child)` lists them.

## Ready-made record types: import ehr

`import ehr;` gives you the standard record types of an electronic health record, so you
don't have to design them yourself: `Patient`, `Encounter`, `VitalSigns`,
`BloodPressure`, `Growth`, `Problem` (with an ICD-10 code), `Allergy`,
`MedicationOrder`, `LabResult` (with a LOINC code), `ClinicalNote`, `Immunization` and
`Procedure` (with a SNOMED code), plus helpers such as `is_allergic`:

```pulse
import ehr;

var p = new Patient(name: "Ama Owusu", born: date("2022-03-14"), sex: Sex.female);
var a = new Allergy(patient: "Patient/1", substance: "penicillin", severity: Severity.severe,
                    reaction: "rash");
echo is_allergic([a], "amoxicillin");
echo drug_family("amoxicillin");
```

```output
true
penicillin
```

`is_allergic` knows drug families, so a penicillin allergy also flags amoxicillin. Read
`pulse/lib/ehr.pulse` to see every type.

`vaccines_due` lists the vaccine doses a child should have had by a date, from the WHO
infant schedule, leaving out the ones already given:

```pulse
import ehr;

var given = [Immunization(patient: "r1", vaccine: "BCG", given: date("2026-01-01")),
             Immunization(patient: "r1", vaccine: "OPV", given: date("2026-01-01")),
             Immunization(patient: "r1", vaccine: "HepB", given: date("2026-01-01"))];
echo vaccines_due(date("2026-01-01"), date("2026-02-20"), given);
```

```output
[Penta 1, OPV 2, PCV 1, Rota 1]
```

Countries add and move vaccines, so check your national schedule. The `meds` library
builds on `MedicationOrder` for dose times and quantities to dispense.

## Encrypted records

A record file holds confidential data, so protect it. `encrypted: true` encrypts every
record with a key made from a passphrase you keep **outside** the program, in the
environment variable `PULSE_DB_KEY`:

```sh
export PULSE_DB_KEY="a long passphrase only the clinic knows"
```

<!-- run: no -->
```pulse
records("clinic.db", encrypted: true);
```

Without the right passphrase the file can't be read, and any change made to it outside
Pulse is detected. Never write the passphrase in a program: Pulse refuses to compile a
password in the code.

## Sharing records between computers: PostgreSQL

A clinic with several computers can share one PostgreSQL database instead of a file:

<!-- run: no -->
```pulse
records("postgres://pulse@db.clinic.local/clinic", encrypted: true);
```

The password comes from `PULSE_DB_PASSWORD`, connections to other computers must use
TLS, and names are encrypted before they reach the server. Everything else in this
chapter works the same. `docs/POSTGRES.md` explains the setup.

## Try it

1. Save three adults, then write a second program that prints how many there are.
2. Change one adult's weight, save it, and print its versions.
3. Save two blood-pressure readings linked to one patient and print them.

Next: [18. Departments and events](18-departments-and-events.md)
