# Modules and libraries

## Importing a file

```text
import "path/file.pulse";
import "path/file";
```

Includes the **declarations** of another file: classes, functions, agents, enums, constants,
protocols. The path is relative to the importing file, and `.pulse` may be left out. Each file
is included once, even if it is imported several times or in a cycle.

An imported file may contain only declarations, `const` and imports. Top-level statements
there are an `ImportError`.

## Importing a library

```text
import name;
```

A single lower-case name loads an installed library from `pulse_modules/name/` in the project
(the nearest folder at or above the program that holds `pulse.json`, otherwise the program's
own folder). A library that is not installed is an `ImportError` with the command to install
it. Libraries are checked exactly like your program, and their own imports are visible to the
program that imports them.

```sh
pulse install stats
```

The available libraries (clinical scores, dosing, renal, growth, maternal, oncology, trials,
CDISC, genomics, HL7, FHIR, OMOP, openEHR, DICOM, DHIS2, statistics, epidemiology, ...), how to
install them and how to publish your own are in [LIBRARIES.md](../LIBRARIES.md).

## The ehr module

`import ehr;` is built in and needs no installation. It provides standard record types:

| Name | Kind |
| :--- | :--- |
| `Patient` | class: confidential `name`, `mrn`, `phone`, `address`; `born`, `sex`, `consent` |
| `Encounter`, `VitalSigns`, `BloodPressure`, `Growth` | classes |
| `Problem` (an `ICD10` code), `Allergy`, `MedicationOrder`, `LabResult` (a `LOINC` test) | classes |
| `ClinicalNote` | class with confidential text |
| `Immunization`, `Procedure`, `WHO_SCHEDULE` | vaccination records and schedule |
| `Sex`, `Severity`, `EncounterStatus` | enums |
| `is_allergic(allergies, drug)` | knows drug families, so a penicillin allergy flags amoxicillin |
| `drug_family(drug)`, `active_problems(problems)`, `was_given(...)`, `vaccines_due(born, on, history)` | functions |

Records point to their patient by record id. The source, `pulse/lib/ehr.pulse`, is the full
documentation.

```pulse
import ehr;

var amoxicillin_ok = !is_allergic([], "amoxicillin");
echo amoxicillin_ok;
echo drug_family("amoxicillin");
```

```output
true
penicillin
```
