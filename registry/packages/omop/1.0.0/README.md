# omop

Write OMOP Common Data Model v5.4 rows (person, visit_occurrence, condition_occurrence, measurement) as CSV, with standard concept IDs for sex, visit type, common LOINC tests and UCUM units.

```pulse
import omop;
var p = person(1, "F", date("2022-03-14"), "a1b2c3");
var q = person_from_dm(2, {"USUBJID": "MAL301-GH01-0001", "SEX": "M", "BRTHDTC": "2019-06"});
var rows = person_csv([p, q]).split("\n");
echo rows[1];                               // 1,8532,2022,3,14,0,0,a1b2c3,F
echo rows[2];                               // 2,8507,2019,6,,0,0,MAL301-GH01-0001,M
var hb = measurement(10, 1, "718-7", 7.9, "g/dL", date("2026-11-28"));
var cr = measurement(11, 1, "1975-2", 1.2, "mg/dL", date("2026-11-28"));
echo unmapped_measurements([hb, cr]);       // [measurement 11: no standard concept for 1975-2]
echo measurement_csv([hb]).split("\n")[1];  // 10,1,3000963,2026-11-28,32817,7.9,8713,,718-7,g/dL
echo gender_concept("female");              // 8532
echo visit_concept("ER");                   // 9203
```

## What it offers

- `OmopPerson`, `OmopVisit`, `OmopCondition`, `OmopMeasurement`; `TYPE_EHR` (32817)
- `gender_concept`, `visit_concept`, `measurement_concept(loinc)` (checks the LOINC digit; 0 when unmapped), `unit_concept(ucum)`
- `person(id, sex, born, source)`, `person_from_dm(id, dm)` (from a CDISC DM row, partial dates allowed), `measurement(...)`, `unmapped_measurements(rows)`
- `person_csv`, `visit_csv` (end before start is refused), `condition_csv`, `measurement_csv`; `csv_cell` quotes commas and quotes

`VOCAB_NOTE`: the concept IDs are the published OHDSI Athena standard concepts; check them against your vocabulary release. Store a pseudonym, not the hospital number, as `person_source_value`.
