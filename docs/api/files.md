# Files, data formats and the web

Every function here reads data **into checked types** or writes data out. A file and a web
request are outputs, like the screen: confidential data can't be written to them
(`PHILeak` before the program runs).

Relative file paths are relative to the folder of the `.pulse` file, not the folder you run
`pulse` from. In the browser simulator (`pulse app`) writes go to a throwaway folder.

| Function | Summary |
| :--- | :--- |
| [`read_text`](#read_text), [`write_text`](#write_text-and-append_text), [`append_text`](#write_text-and-append_text), [`file_exists`](#file_exists) | text files |
| [`load`](#load) | rows of a CSV file as checked objects |
| [`to_json`](#to_json), [`from_json`](#from_json), [`read_json`](#read_json), [`write_json`](#write_json) | JSON |
| [`sha256`](#sha256) | a SHA-256 fingerprint of text |
| [`hl7_field`](#hl7_field), [`hl7_segments`](#hl7_segments) | HL7 version 2 messages |
| [`load_fhir`](#load_fhir), [`export_fhir`](#export_fhir) | FHIR R4 bundles |
| [`http_get`](#http_get-and-http_post), [`http_post`](#http_get-and-http_post) | call a web service |

---

## read_text

```text
read_text(path: Text) -> Text
```

The whole content of a UTF-8 text file. A byte order mark at the start is ignored.

**Errors**

- `DataError` (catchable): the file can't be read (it doesn't exist, or no permission).

## write_text and append_text

```text
write_text(path: Text, content: Text) -> None
append_text(path: Text, content: Text) -> None
```

`write_text` creates the file or replaces its content. `append_text` adds to the end, creating
the file if needed. Neither adds a newline for you. Every write is recorded in the audit log.

**Errors**

- `DataError` (catchable): the file can't be written.
- `PHILeak` (before running): `content` is confidential.

## file_exists

```text
file_exists(path: Text) -> Bool
```

Whether a file or folder exists at `path`.

**Example** for the four text-file functions:

```pulse
write_text("handover.txt", "Bed A1: stable\n");
append_text("handover.txt", "Bed A2: recheck lactate at 14:00\n");
echo file_exists("handover.txt");
echo read_text("handover.txt").split("\n").length;
try {
    echo read_text("missing.txt");
} catch (Exception e) {
    echo e;
}
```

```output
true
3
cannot read missing.txt: No such file or directory
```

---

## load

```text
load(Class, from: Text) -> List<Class>
```

Reads a CSV file into a list of objects. The first row names the fields; columns that are not
fields are ignored. Each cell is converted to its field's type: a bare number gets the field's
unit, and a value with another unit of the same kind is converted (`20000 g` into `kg`). Every
row is checked like an object written in the program, limits included.

**Parameters**

- `Class`: the class to build. A class name, not a value.
- `from` (*Text*, named): the CSV file.

**Errors**

- `DataError` (catchable): a missing column, or a cell that can't be read as its type. The
  message names the file and row.
- `PhysiologicalLimit` (not catchable): a value outside a field's `limit`.

<!-- file: children.csv -->
```csv
name,age,weight
Abena Owusu,4,16 kg
Kofi Mensah,6,20000 g
Esi Boateng,2,12
```

```pulse
class Child {
    confidential String name;
    int age;
    kg weight limit 2 kg .. 80 kg;
}
List<Child> children = load(Child, from: "children.csv");
foreach ($children as $c) {
    echo "age {c.age}: {c.weight}";
}
```

```output
age 4: 16 kg
age 6: 20 kg
age 2: 12 kg
```

---

## to_json

```text
to_json(value) -> Text
```

Any value as JSON text on one line. Quantities are written as
`{"value": 128, "unit": "bpm"}`, dates as `"YYYY-MM-DD"`, objects as JSON objects.

## from_json

```text
from_json(json: Text, as: Type) -> Type
```

Reads JSON text into a checked type: a class, `List<T>`, `Map<Text, T>`, a unit, `Number`,
`Text` or `Bool`. For a quantity field, a bare number (in the field's unit), a text such as
`"16 kg"`, or `{"value": 16, "unit": "kg"}` are all accepted and converted. Extra keys are
ignored.

**Errors**

- `DataError` (catchable): the text is not valid JSON, a field is missing, or a value doesn't
  fit its type.

## read_json

```text
read_json(path: Text, as: Type) -> Type
```

`from_json` of a file's content.

## write_json

```text
write_json(path: Text, value) -> None
```

Writes `value` as indented JSON, followed by a newline.

**Example** for the JSON functions:

```pulse
class Observation {
    bpm heartRate;
    degC temperature;
}
var obs = new Observation(heartRate: 128 bpm, temperature: 38.6 degC);
echo to_json(obs);
var typed = from_json('{"heartRate": 140, "temperature": "38.5 degC"}', as: Observation);
echo typed;
write_json("obs.json", [obs, typed]);
List<Observation> back = read_json("obs.json", as: List<Observation>);
echo back.length;
try {
    var bad = from_json('{"heartRate": "fast"}', as: Observation);
} catch (Exception e) {
    echo e;
}
```

```output
{"heartRate": {"value": 128, "unit": "bpm"}, "temperature": {"value": 38.6, "unit": "degC"}}
Observation(heartRate: 140 bpm, temperature: 38.5 degC)
2
JSON does not match Observation: value.heartRate: 'fast' is not a number
```

---

## sha256

```text
sha256(t: Text) -> Text
```

The SHA-256 fingerprint of the text (UTF-8), as 64 hexadecimal characters. Use it to check that
a file has not changed. It is **not** a way to hide confidential data: use
[`pseudonymize`](privacy.md#pseudonymize), which uses a secret key.

```pulse
var h = sha256("hello");
echo h.length;
echo h.substring(0, 12);
```

```output
64
2cf24dba5fb0
```

---

## hl7_field

```text
hl7_field(message: Text, path: Text) -> Text
```

One value from an HL7 v2 message (segments on separate lines, fields separated by `|`).
`path` is `SEG-field`, `SEG-field.component` or `SEG-field.component.subcomponent`, such as
`"OBX-5"` or `"PID-5.1"`. The first segment with that name is used; for repeated segments,
loop over [`hl7_segments`](#hl7_segments). An empty field gives `""`.

Values from segments that identify a person (`PID`, `PD1`, `NK1`, `GT1`, `IN1`, `IN2`, `MRG`,
`PV1`) are **confidential automatically**.

**Errors**

- `TypeError` (before running): a path that is not written like `"OBX-5"`.
- `DataError` (catchable): the message has no such segment.

## hl7_segments

```text
hl7_segments(message: Text, name: Text) -> List<Text>
```

Every segment named `name` (such as `"OBX"`), each as its own one-line message that
`hl7_field` can read.

**Example**

```pulse
String msg = 'MSH|^~\&|LAB|KBTH|EHR|KBTH|202611280800||ORU^R01|MSG001|P|2.5
PID|1||KBTH-001234||Owusu^Ama||20220314|F
OBX|1|NM|2823-3^Potassium^LN||5.9|mmol/L|3.5-5.1|H
OBX|2|NM|2951-2^Sodium^LN||138|mmol/L|135-145|N';
echo hl7_field(msg, "MSH-9.1");
for (obx in hl7_segments(msg, "OBX")) {
    echo hl7_field(obx, "OBX-3.2") + ": " + hl7_field(obx, "OBX-5") + " " + hl7_field(obx, "OBX-6");
}
```

```output
ORU
Potassium: 5.9 mmol/L
Sodium: 138 mmol/L
```

---

## load_fhir

```text
load_fhir(Class, from: Text) -> List<Class>
```

Reads a FHIR R4 `Bundle` (JSON). One object is built for each `Patient` resource. Each field
says where its value comes from with `fhir "..."`:

| Field annotation | Value |
| :--- | :--- |
| `fhir "Patient.name"`, `"Patient.age"`, `"Patient.birthDate"`, `"Patient.gender"`, `"Patient.identifier"` | from the Patient resource |
| `fhir "<LOINC code>"`, such as `"29463-7"` (body weight) | the latest `Observation` with that code for the patient |

Units are converted from UCUM codes (`Cel`, `[degF]`, `[lb_av]`, `kg`, ...). Identifying
fields (name, identifier, birth date) must be `confidential`, or the program is refused before
it runs.

**Errors**

- `FhirError` (before running): an annotation Pulse can't read, or an identifying field that
  is not confidential.
- `DataError` (catchable): the file is not a Bundle, or a patient is missing a value.
- `PhysiologicalLimit`: a value outside a field's `limit`.

## export_fhir

```text
export_fhir(to: Text) -> None
```

Writes every dose given in this run with `administer()` as a FHIR `Bundle` of
`MedicationAdministration` resources, each with its sign-off and reason.

**Example**

<!-- file: ward.json -->
```json
{"resourceType": "Bundle", "type": "collection", "entry": [
  {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"given": ["Abena"], "family": "Owusu"}],
                "birthDate": "2022-06-10"}},
  {"resource": {"resourceType": "Observation", "id": "o1", "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "29463-7"}]},
                "subject": {"reference": "Patient/p1"}, "effectiveDateTime": "2026-11-27T09:00:00Z",
                "valueQuantity": {"value": 35.3, "unit": "lb", "system": "http://unitsofmeasure.org", "code": "[lb_av]"}}}
]}
```

```pulse
class Child {
    confidential String name  fhir "Patient.name";
    kg weight                 fhir "29463-7";
}

agent DoseAgent {
    function mg propose(Deidentified<Child> c) {
        return c.weight * 15 mg/kg because "15 mg/kg";
    }
    constraint ceiling(mg dose) {
        require dose <= 1 g else "more than 1 g";
    }
}

List<Child> ward = load_fhir(Child, from: "ward.json");
echo round(ward[0].weight, 1);
var p = new DoseAgent().propose(ward[0].deidentify());
signoff(p, by: "Nurse Akua");
administer(p);
export_fhir(to: "given.json");
echo read_text("given.json").contains("MedicationAdministration");
```

```output
16 kg
ADMINISTERED 240.177 mg (signed off by Nurse Akua)
Saved 1 given dose(s) as FHIR to given.json
true
```

---

## http_get and http_post

```text
http_get(url: Text, headers: Map<Text, Text> = {}) -> Text
http_post(url: Text, body: Text, headers: Map<Text, Text> = {}) -> Text
```

Call a web service and return the body of its answer as text; read JSON answers with
[`from_json`](#from_json). `http_post` sends `body` with `Content-Type: application/json`
when it starts with `{` or `[`, otherwise `text/plain`, unless `headers` says otherwise. Both
give up after 15 seconds. Each call (method and address, without the query string) is recorded
in the audit log.

**Errors**

- `PHILeak` (before running): confidential data in the address, body or headers.
- `SecretInCode` (before running): a password or token written in the program, such as an
  `Authorization` header. Read secrets from a file or the environment instead.
- `DataError` (catchable): the address doesn't start with `http://` or `https://`, the server
  can't be reached, or it answers with an HTTP error (the message has the status code).

This example is only checked, not run, because it needs a network:

<!-- run: check -->
```pulse
class LabResult {
    String test;
    mmol/L value;
}

try {
    String answer = http_get("https://lab.example.invalid/api/results/LAB778");
    var r = from_json(answer, as: LabResult);
    echo r.test + ": " + r.value;
} catch (Exception e) {
    echo "lab service unavailable: " + e;
}
```

```output
example.pulse: verified OK (units, PHI flow, safety cage)
```
