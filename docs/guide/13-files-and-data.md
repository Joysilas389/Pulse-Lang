# 13. Files and data

Clinical programs read data from many places: text files, spreadsheets exported as CSV,
JSON from web services, HL7 messages from lab machines and FHIR records from hospital
systems. Pulse reads them all **into checked types**, so a wrong unit or an impossible
value is caught when it arrives, not three steps later.

File paths are relative to the folder of your `.pulse` file.

## Text files

```pulse
write_text("handover.txt", "Bed A1: stable\n");
append_text("handover.txt", "Bed A2: recheck lactate at 14:00\n");

echo file_exists("handover.txt");
echo read_text("handover.txt");
```

```output
true
Bed A1: stable
Bed A2: recheck lactate at 14:00
```

## CSV files: tables of patients

A CSV file is a table saved as text, one row per line, with commas between the columns.
Spreadsheets such as Excel and Google Sheets can save CSV. Here is `children.csv`:

<!-- file: children.csv -->
```csv
name,age,weight,temperature
Abena Owusu,4,16 kg,38.9 degC
Kofi Mensah,6,20000 g,37.4 degC
Esi Boateng,2,12,39.4 degC
```

`load(Class, from: "file.csv")` reads it into a list of objects. The first row names the
fields:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
    degC temperature;
}

List<Child> children = load(Child, from: "children.csv");
foreach ($children as $c) {
    echo "age {c.age}, {c.weight}, {c.temperature}";
}
```

```output
age 4, 16 kg, 38.9 degC
age 6, 20 kg, 37.4 degC
age 2, 12 kg, 39.4 degC
```

Look at the weights: `16 kg`, `20000 g` and a bare `12` all became kilograms, because the
field says `kg`. A bare number means the field's own unit.

Every row gets the same checks as an object written in the program, including limits.
Here row 3 has a typing slip, 120 kg instead of 12:

<!-- file: bad_children.csv -->
```csv
name,age,weight,temperature
Abena Owusu,4,16 kg,38.9 degC
Esi Boateng,2,120 kg,39.4 degC
```

```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
    degC temperature;
}
echo "Loading the ward list";
List<Child> children = load(Child, from: "bad_children.csv");
echo "never printed";
```

```output
Loading the ward list
example.pulse:8:28: runtime error [PhysiologicalLimit] bad_children.csv row 3: Child.weight = 120 kg is outside the allowed range 2 kg .. 80 kg
      8 | List<Child> children = load(Child, from: "bad_children.csv");
        |                            ^
```

The error names the file and the row, so the person who typed it can fix it. An
impossible value is a safety stop (chapter 10), so even a `try` around `load` can't
ignore it. Data that is merely unreadable, such as `sixteen` in a number column, is a
`DataError`, which `catch` can handle.

## JSON

JSON is the format web services and many apps use. `to_json` turns any value into JSON
text, and `from_json` reads JSON text into a checked type:

```pulse
class Observation {
    bpm heartRate;
    degC temperature;
    percent spo2;
}

var obs = new Observation(heartRate: 128 bpm, temperature: 38.6 degC, spo2: 95 percent);
String json = to_json(obs);
echo json;

var back = from_json(json, as: Observation);
echo back.heartRate;

var typed = from_json('{"heartRate": 140, "temperature": "38.5 degC", "spo2": {"value": 93, "unit": "percent"}}',
                      as: Observation);
echo typed;
```

```output
{"heartRate": {"value": 128, "unit": "bpm"}, "temperature": {"value": 38.6, "unit": "degC"}, "spo2": {"value": 95, "unit": "percent"}}
128 bpm
Observation(heartRate: 140 bpm, temperature: 38.5 degC, spo2: 93 percent)
```

The JSON text is in single quotes, so its `{` and `"` are plain characters (chapter 4).

Quantities are written as `{"value": 128, "unit": "bpm"}`. When reading, Pulse also
accepts a bare number (in the field's unit), a text such as `"16 kg"`, or that value-unit
form, and converts to the field's unit.

Files work the same way with `write_json` and `read_json`:

```pulse
class Bed {
    String id;
    bool occupied;
}
List<Bed> beds = [new Bed(id: "A1", occupied: true), new Bed(id: "A2", occupied: false)];
write_json("beds.json", beds);

List<Bed> loaded = read_json("beds.json", as: List<Bed>);
echo loaded.count(b -> !b.occupied);
echo read_text("beds.json");
```

```output
1
[
  {
    "id": "A1",
    "occupied": true
  },
  {
    "id": "A2",
    "occupied": false
  }
]
```

Missing fields and bad values are a `DataError`; extra keys in the JSON are ignored.

## Privacy and files

A file is an output, like the screen. Writing confidential data is refused, so a
de-identified copy must be written instead:

```pulse
class Child {
    confidential String name;
    int age;
}
var c = new Child(name: "Abena Owusu", age: 4);
write_json("child.json", c);
write_json("child_safe.json", c.deidentify());
```

```output
example.pulse:6:26: error [PHILeak] confidential data reaches write_json()
      6 | write_json("child.json", c);
        |                          ^
        = hint: de-identify it first: a file is an output, like print()

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

## HL7 v2 messages

Most hospital lab machines and older systems send **HL7 version 2** messages: lines of
fields separated by `|`. Each line is a **segment** that starts with its name. `MSH` is
the header, `PID` the patient, `OBX` an observation (a result):

```pulse
String msg = 'MSH|^~\&|LAB|KBTH|EHR|KBTH|202611280800||ORU^R01|MSG001|P|2.5
PID|1||KBTH-001234||Owusu^Ama||20220314|F
OBX|1|NM|2823-3^Potassium^LN||5.9|mmol/L|3.5-5.1|H
OBX|2|NM|2951-2^Sodium^LN||138|mmol/L|135-145|N';

echo hl7_field(msg, "MSH-9.1");                 // message type
for (obx in hl7_segments(msg, "OBX")) {
    String test = hl7_field(obx, "OBX-3.2");
    String value = hl7_field(obx, "OBX-5");
    String unit = hl7_field(obx, "OBX-6");
    String flag = hl7_field(obx, "OBX-8");
    echo "{test}: {value} {unit} [{flag}]";
}
```

```output
ORU
Potassium: 5.9 mmol/L [H]
Sodium: 138 mmol/L [N]
```

`"OBX-3.2"` means segment OBX, field 3, component 2. Fields from patient segments
(`PID`, `NK1`, `PV1` and others) are confidential automatically, so this is refused:

```pulse
String msg = 'MSH|^~\&|LAB|KBTH|EHR|KBTH|202611280800||ORU^R01|MSG001|P|2.5
PID|1||KBTH-001234||Owusu^Ama||20220314|F';
echo hl7_field(msg, "PID-5");
```

```output
example.pulse:3:15: error [PHILeak] confidential data reaches print()
      3 | echo hl7_field(msg, "PID-5");
        |               ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

## FHIR records

**FHIR** is the modern standard for exchanging health records, used by most new hospital
systems. A FHIR *Bundle* is a JSON file holding Patient, Observation and other resources.
`load_fhir(Class, from: "bundle.json")` reads patients and their latest observations
into your class:

<!-- run: no -->
```pulse
class Child {
    confidential String name  fhir "Patient.name";
    int age                   fhir "Patient.age";
    kg weight limit 2 kg .. 80 kg   fhir "29463-7";    // LOINC code for body weight
    degC temperature          fhir "8310-5";           // LOINC code for body temperature
}
List<Child> children = load_fhir(Child, from: "ward_fhir.json");
```

Units are converted from FHIR's UCUM codes (`Cel`, `[degF]`, `[lb_av]`, ...), and
identifying fields must be `confidential`. `export_fhir(to: "file.json")` writes every dose
given as a FHIR `MedicationAdministration`. A complete working example is
`examples/fever/ward_fhir.pulse` (run it with
`pulse run --mock examples/fever/ward_fhir_answers.json examples/fever/ward_fhir.pulse`).

## Try it

1. Make a CSV file of four adults with weight and height, load it, and print each BMI.
2. Write the de-identified list to a JSON file and read it back.
3. Add a third `OBX` line for glucose to the HL7 message and print it.

Next: [14. Medical language](14-medical-language.md)
