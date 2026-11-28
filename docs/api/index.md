# Built-in function reference

Every function, method and value that comes with Pulse, grouped by area. Each entry gives the
signature, parameters, return value, the errors it can raise, and an example whose output was
produced by running it.

New to Pulse? Start with the [tutorial](../guide/00-start-here.md). For the syntax itself
(statements, classes, agents), see the [language reference](../reference/index.md).

## Reading the signatures

```text
format(x: Number | Quantity, decimals: Number) -> Text
```

- Parameters before the first named one are **positional**. Parameters shown after the first
  value, such as `decimals:`, are usually **named**: write `format(x, decimals: 2)`.
- `= value` marks an optional parameter and its default.
- `Quantity` means a number with a unit (`16 kg`). Functions that need a plain `Number` say so;
  divide a quantity by its unit to get one (`weight / 1 kg`).
- `-> None` means the function gives back nothing.
- **Errors** marked *before running* are found by `pulse check`: the program does not start.
  Errors marked *catchable* can be handled with `try`/`catch`. Safety stops
  (`PhysiologicalLimit`, `SafetyViolation`, `SafetyCage`, `LoopLimit`) can't be caught.

## Pages

| Page | Covers |
| :--- | :--- |
| [Output and conversion](core.md) | `print`, `echo`, `text`, `number`, `is_number`, `format`, `log` |
| [Numbers and maths](math.md) | `round`, `floor`, `ceil`, `abs`, `min`, `max`, `sum`, `range`, `sqrt`, `pow`, `ln`, `exp`, `log10`, `erf`, `lgamma`, `random_int`, `shuffle`, `random_seed` |
| [Text](text.md) | `.length`, `.upper`, `.lower`, `.trim`, `.contains`, `.split`, `.substring`, patterns, ... |
| [Collections](collections.md) | `List`, `Map`, `Set`, `Queue` and their methods; lambdas |
| [Dates, time and codes](dates.md) | `date`, `today`, `age_years`, `now`, `wait`, `ICD10`, `ICD11`, `LOINC`, `SNOMED` |
| [Files, data formats and the web](files.md) | text files, CSV, JSON, HL7 v2, FHIR, `sha256`, `http_get`, `http_post` |
| [Clinical text](clinical-text.md) | `redact`, `extract`, `mentions` |
| [Agents, AI and the safety cage](agents.md) | `consult`, `Proposal`, `signoff`, `administer`, `panel`, `resolve`, dose history |
| [Asking people](people.md) | `form`, `choose`, `pick`, `confirm` |
| [Saved records](records.md) | `records`, `save`, `find`, `find_by_id`, `id_of`, `versions_of` |
| [Departments, events and alerts](teamwork.md) | `refer`, `handover`, `inbox`, `accept`, `decline`, `complete`, `responsible`, `alert`, `clear_alert`, `alerts` |
| [Privacy, consent and audit](privacy.md) | `.deidentify`, `pseudonymize`, `declassify`, `has_consent`, `same_patient`, `audit_log`, `verify_audit` |

Standard libraries (`import stats;`, `import standardize;`, ...) are documented in
[LIBRARIES.md](../LIBRARIES.md).

## A to Z

| Name | Page |
| :--- | :--- |
| `abs` | [maths](math.md#abs) |
| `accept` | [departments](teamwork.md#accept-decline-and-complete) |
| `administer` | [agents](agents.md#administer) |
| `age_days`, `age_months`, `age_years` | [dates](dates.md#age_years-age_months-and-age_days) |
| `alert`, `alerts` | [alerts](teamwork.md#alert) |
| `append_text` | [files](files.md#write_text-and-append_text) |
| `audit_log` | [privacy](privacy.md#audit_log) |
| `ceil` | [maths](math.md#floor-and-ceil) |
| `choose` | [people](people.md#choose) |
| `clear_alert` | [alerts](teamwork.md#clear_alert) |
| `complete` | [departments](teamwork.md#accept-decline-and-complete) |
| `confirm` | [people](people.md#confirm) |
| `consult` | [agents](agents.md#consult) |
| `date` | [dates](dates.md#date) |
| `declassify` | [privacy](privacy.md#declassify) |
| `decline` | [departments](teamwork.md#accept-decline-and-complete) |
| `.deidentify()` | [privacy](privacy.md#deidentify) |
| `doses_given` | [agents](agents.md#doses_given-and-total_given) |
| `echo` | [output](core.md#echo) |
| `erf` | [maths](math.md#erf-and-lgamma) |
| `exp` | [maths](math.md#ln-exp-and-log10) |
| `export_fhir` | [files](files.md#export_fhir) |
| `extract` | [clinical text](clinical-text.md#extract) |
| `file_exists` | [files](files.md#file_exists) |
| `find`, `find_by_id` | [records](records.md#find) |
| `floor` | [maths](math.md#floor-and-ceil) |
| `form` | [people](people.md#form) |
| `format` | [output](core.md#format) |
| `from_json` | [files](files.md#from_json) |
| `given_doses` | [agents](agents.md#given_doses) |
| `handover` | [departments](teamwork.md#refer-and-handover) |
| `has_consent` | [privacy](privacy.md#has_consent) |
| `hl7_field`, `hl7_segments` | [files](files.md#hl7_field) |
| `http_get`, `http_post` | [files](files.md#http_get-and-http_post) |
| `ICD10`, `ICD11` | [dates and codes](dates.md#clinical-codes) |
| `id_of` | [records](records.md#id_of) |
| `inbox` | [departments](teamwork.md#inbox) |
| `is_number` | [output](core.md#is_number) |
| `lgamma` | [maths](math.md#erf-and-lgamma) |
| `ln`, `log10` | [maths](math.md#ln-exp-and-log10) |
| `load` | [files](files.md#load) |
| `load_fhir` | [files](files.md#load_fhir) |
| `log` | [output](core.md#log) |
| `LOINC` | [dates and codes](dates.md#clinical-codes) |
| `max`, `min` | [maths](math.md#min-and-max) |
| `mentions` | [clinical text](clinical-text.md#mentions) |
| `now` | [dates](dates.md#now-and-wait) |
| `number` | [output](core.md#number) |
| `panel` | [agents](agents.md#panel) |
| `pick` | [people](people.md#pick) |
| `pow` | [maths](math.md#pow) |
| `print` | [output](core.md#print) |
| `pseudonymize` | [privacy](privacy.md#pseudonymize) |
| `queue` | [collections](collections.md#queue) |
| `random_int`, `random_seed` | [maths](math.md#random_int) |
| `range` | [maths](math.md#range) |
| `read_json` | [files](files.md#read_json) |
| `read_text` | [files](files.md#read_text) |
| `records` | [records](records.md#records) |
| `redact` | [clinical text](clinical-text.md#redact) |
| `refer` | [departments](teamwork.md#refer-and-handover) |
| `resolve` | [agents](agents.md#resolve) |
| `responsible` | [departments](teamwork.md#responsible) |
| `round` | [maths](math.md#round) |
| `same_patient` | [privacy](privacy.md#same_patient) |
| `save` | [records](records.md#save) |
| `set` | [collections](collections.md#set) |
| `sha256` | [files](files.md#sha256) |
| `shuffle` | [maths](math.md#shuffle) |
| `signoff` | [agents](agents.md#signoff) |
| `SNOMED` | [dates and codes](dates.md#clinical-codes) |
| `sqrt` | [maths](math.md#sqrt) |
| `sum` | [maths](math.md#sum) |
| `text` | [output](core.md#text) |
| `to_json` | [files](files.md#to_json) |
| `today` | [dates](dates.md#today) |
| `total_given` | [agents](agents.md#doses_given-and-total_given) |
| `verify_audit` | [privacy](privacy.md#verify_audit) |
| `versions_of` | [records](records.md#versions_of) |
| `wait` | [dates](dates.md#now-and-wait) |
| `write_json` | [files](files.md#write_json) |
| `write_text` | [files](files.md#write_text-and-append_text) |
