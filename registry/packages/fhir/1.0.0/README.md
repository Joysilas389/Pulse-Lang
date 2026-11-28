# fhir

Build FHIR R4 (4.0.1) resources and Bundles that are checked before they are sent: IDs, codes, dates, LOINC check digits and references inside the Bundle.

```pulse
import fhir;
var p = patient_resource("p1", "Owusu", "Ama", "female", "2022-03-14");
var o = observation_resource("o1", "p1", "718-7", "Hemoglobin", 7.9, "g/dL", "2026-11-28T08:30:00Z", "laboratory");
echo p.reference();                               // Patient/p1
echo o.references;                                // [Patient/p1]
echo fhir_date_valid("2026-02-29");               // false
echo fhir_datetime_valid("2026-11-28T08:30:00");  // false
var b = bundle("transaction", "https://fhir.example.org/fhir");
b.add(p);
b.add(o);
echo bundle_problems(b);                          // []
b.add(observation_resource("o2", "p2", "718-7", "Hemoglobin", 8.1, "g/dL", "2026-11-28T09:30:00Z", "laboratory"));
echo bundle_problems(b);                          // [Observation/o2 refers to Patient/p2, which is not in the Bundle]
```

## What it offers

- `FHIR_VERSION`, `FhirResource` (`resource_type`, `id`, `json`, `references`, `reference()`), `FhirBundle`
- Primitive checks: `fhir_id_valid`, `fhir_code_valid`, `fhir_date_valid`, `fhir_datetime_valid` (time zone required), `fhir_instant_valid`
- `patient_resource`, `observation_resource` (LOINC check digit, UCUM unit, category), `condition_resource` (SNOMED CT, ICD-10 or ICD-11 code, clinical status)
- `bundle(type, base_url)` (transaction, batch, collection, document, message), `bundle_problems(b)` (duplicates, dangling references), `bundle_json(b)` (refuses a Bundle with problems; PUT requests for transaction and batch)

Code checks come from `terminology`. HL7 v2 is in `hl7`, OMOP in `omop`.
