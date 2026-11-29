# Pulse libraries

A library is shared Pulse code: functions, record types, agents and constants that many
programs can use.

```sh
pulse libs                 # what is installed and what is available
pulse install fluids       # install (also: fluids@1.0.0, or a folder path)
pulse install              # install everything listed in pulse.json
pulse remove fluids
```

In Argon use the **Libraries** panel. Then in your program:

```pulse
import fluids;
echo maintenance_rate(14 kg);      // 48 mL/h
```

## Available now

| Library | What it gives you |
| :--- | :--- |
| `fluids` | Holliday-Segar maintenance fluids (`maintenance_rate`, `maintenance_rate_capped`, `maintenance_daily`), `deficit(weight, dehydration)`; from 1.1.0 WHO dehydration assessment and plans A/B/C, ORS, boluses, Parkland burns fluids, urine output and fluid balance |
| `gcs` | Glasgow Coma Scale: `gcs_total(eye, verbal, motor)`, `gcs_severity(total)`, `airway_at_risk(total)` |
| `bmi` | Adult body mass index: `bmi(weight, height)`, `bmi_category(value)` (WHO bands; not for children) |
| `renal` | eGFR (CKD-EPI 2021, bedside Schwartz), Cockcroft-Gault, KDIGO CKD, albuminuria and AKI stages, renal dose bands |
| `vitals` | NEWS2 and its response, qSOFA, SIRS, shock index, MAP, APLS normal ranges for children, IMCI fast breathing |
| `scores` | GCS (from `gcs`, which it imports), APGAR, CURB-65, CHA2DS2-VASc, HAS-BLED, Wells PE, McIsaac, Child-Pugh, MELD |
| `dosing` | body surface area, ideal and adjusted body weight, dose by weight or surface with ceilings, renal adjustment, volumes, infusion and drip rates, dilutions |
| `labs` | reference ranges with L/H/LL/HH flags, WHO anaemia grades, conventional/SI unit conversion, HbA1c, anion gap, corrected calcium and sodium, osmolality, LDL |
| `growth` | WHO z-scores from WHO LMS tables, percentiles, wasting/stunting/underweight, MUAC, SAM and MAM, where to treat SAM, expected weight, mid-parental height |
| `maternal` | EDD and gestational age, term categories, WHO ANC schedule, fundal height, hypertension in pregnancy, magnesium sulfate checks, Bishop score, partograph, PPH, obstetric shock index (uses `vitals`) |
| `meds` | frequencies and dose times, active orders, tablets and liquid to dispense, high-alert medicines, a starter set of serious interactions, reconciliation (uses ehr's `MedicationOrder`) |
| `oncology` | ECOG and Karnofsky, TNM parsing, carboplatin (Calvert), capped BSA, dose reduction and banding, anthracycline limits, cycle dates, RECIST 1.1, febrile neutropenia (uses `renal`, `dosing`, `labs`) |
| `trials` | studies and arms, subject numbers, eligibility, reproducible block randomisation, visit windows, missed visits, enrolment progress, deviations |
| `ecrf` | OpenClinica-style eCRFs: items, edit checks, queries, record status and locking, double data entry, CDISC ODM 1.3.2 metadata and data |
| `safety` | adverse events, CTCAE v5.0 grades, ICH E2A seriousness, WHO-UMC causality, SUSARs and reporting deadlines, MedDRA code checks (no licensed terms), incidence rates |
| `cdisc` | SDTM DM, AE, VS, LB, CM and ADaM ADSL, controlled terminology, study days, conformance checks, Dataset-JSON 1.1 and CSV (uses `trials`, `safety`, `terminology`) |
| `standardize` | standardization agents: rules map raw values to CDISC terms and ISO dates; `StandardizationAgent` proposes the rest inside the safety cage (uses `cdisc`) |
| `sequence` | DNA, RNA and protein checks, complements, GC content, melting temperature, translation with the standard genetic code, ORFs, motifs, k-mers, Hamming distance, FASTA |
| `genomics` | genome builds (GRCh37/38), chromosome names and order, regions, genes, HGVS parsing, depth and breadth of coverage, FASTQ reads and Phred scores, trimming (uses `sequence`) |
| `variants` | VCF parsing (multi-allelic split, INFO, genotypes), variant types, Ti/Tv, frameshifts, zygosity, allele frequency, Hardy-Weinberg, carrier frequency, ACMG/AMP 2015 combining rules (uses `genomics`) |
| `pharmacogenomics` | star-allele diplotypes, CPIC activity scores and phenotypes for CYP2D6, CYP2C19, CYP2B6, TPMT, DPYD, with advice for codeine, clopidogrel, efavirenz, thiopurines, fluoropyrimidines |
| `stats` | summaries, normal/t/chi-square/binomial distributions, Wilson and exact intervals, Welch t, chi-square, Fisher exact, correlation, linear fit, Kaplan-Meier survival |
| `epi` | 2x2 tables, risk and odds ratios, NNT, diagnostic accuracy and likelihood ratios, incidence rates, SMR, vaccine effectiveness, direct standardisation, ISO and epidemiological (MMWR) weeks (uses `stats`) |
| `hl7` | HL7 v2: separators read from MSH, header checks, OBX observations, repetitions, escaping, OBX and ACK building; PID values stay confidential |
| `fhir` | FHIR R4 Patient, Observation and Condition resources and Bundles, with ID, code, date, LOINC and reference checks (uses `terminology`) |
| `omop` | OMOP CDM v5.4 person, visit, condition and measurement rows as CSV, standard concepts for sex, visit type, common LOINC tests and UCUM units (uses `terminology`) |
| `openehr` | archetype IDs and openEHR FLAT compositions with checked paths, units and vital signs |
| `dicom` | DICOM headers from dcmdump text, tag and UID checks, Basic Profile header de-identification with burned-in text warnings (no pixels loaded) |
| `dhis2` | DHIS2 UIDs, period strings (ISO and epidemiological weeks), value type checks, duplicate merging, data value set JSON (uses `epi`) |
| `terminology` | ICD-11 and ICD-10 chapters, ICD-11 stems and extension codes, an ICD-10 to ICD-11 starter map, LOINC and SNOMED CT check digits and common codes |

**1.1.0 versions (Pulse 1.14.1).** After an outside review: `sequence` (IUPAC codes, soft-masked
bases), `genomics` (BED intervals with `to_bed`/`from_bed`, Phred+64), `variants` (confidential
genotypes, spanning deletions, per-allele genotypes at multi-allelic sites, exact Hardy-Weinberg
test), `pharmacogenomics` (unknown alleles are "indeterminate", never *1; CYP2D6 copy number),
`standardize` (input cleaning before the agent, SHA-256-signed sign-offs, partial and timed
dates), `dosing` (impossible weights refused, rounding modes), `growth` (damaged WHO tables fail,
the WHO 0.7 cm rule), `oncology` (`calvert_dose` with or without the 125 mL/min cap, carboplatin
warnings, full RECIST 1.1), `maternal` (45-week limit, LMP versus ultrasound dating), `meds`
(`InteractionReport` that is never "exhaustive"), `ecrf` (hash-chained audit trail, audited
unlock) and `cdisc` (ISO 8601 partial dates and times, SDTM name checks, pinned CT version).

**Pulse 1.15: one formula, one place.** Statistics now live only in `stats` and epidemiology only
in `epi`. `growth` 1.1.0 takes `normal_cdf` from `stats`, `genomics` 1.1.0 takes `mean` from
`stats`, and `safety` 1.1.0 works out incidence and rates per 100 patient-years with `epi`
(`cdisc` 1.1.0 now uses `safety` 1.1.0). A test checks that the libraries never import each
other in a circle.
Each README has a "New in 1.1.0" list. The 1.0.0 versions stay in the registry unchanged.

**No overlaps.** Each formula lives in one library. A library that needs another's formula
lists it in `"dependencies"` and imports it, and importing a library gives you everything it
imports too (`import scores;` also gives `gcs_total`). No two libraries declare the same
name, so a program can import any combination.

A library can depend on another (`"dependencies"` in its `pulse-lib.json`); `pulse install`
installs the dependencies first.

Each library's README is in Argon's **Docs** panel once it is installed. Always check clinical
formulas against your local guidelines.

## Projects

A project is a folder with a `pulse.json` (made by `pulse new`, `pulse init`, or the first
`pulse install`):

```json
{ "name": "my-clinic", "version": "0.1.0", "dependencies": { "fluids": "1.0.0" } }
```

Libraries are installed into `pulse_modules/` inside the project. Keep `pulse.json` in git and
leave `pulse_modules/` out; `pulse install` brings them back.

## Why libraries are safe

- A library contains only Pulse code and text (`.pulse`, `.md`, `.json`, `.csv`, `.txt`), never
  Python, so it can't run hidden code on your device.
- Before it is installed, a library is compiled with all of Pulse's checks (units, privacy,
  safety cage). A library that leaks confidential data, or that runs statements instead of only
  declaring things, is refused.
- Every file's SHA-256 checksum must match the registry's list; a changed file is refused.
- Online registries must use https.

## Where libraries come from

1. `PULSE_REGISTRY` (a folder or an https address), if set;
2. the `registry/` folder of your Pulse checkout (works offline; `git pull` brings new libraries);
3. the online registry in the Pulse-Lang GitHub repository.

## Writing a library

Pulse makes the starter files for you:

```sh
pulse lib new apgar -d "Apgar score at 1 and 5 minutes"
```

This creates `libs/apgar/` in your project:

```
libs/apgar/
  pulse-lib.json      name, version, description, main file, files, dependencies
  apgar.pulse         the library: declarations only (functions, classes, enums, const, agents)
  apgar_test.pulse    its tests; it starts with import "apgar.pulse";
  README.md           how to use it
```

```json
{ "name": "apgar", "version": "0.1.0", "description": "Apgar score at 1 and 5 minutes",
  "main": "apgar.pulse", "files": ["apgar.pulse", "apgar_test.pulse", "README.md"], "dependencies": {} }
```

Then take it through its life:

| Step | Command | What it does |
| :--- | :--- | :--- |
| Check | `pulse lib check libs/apgar` | it compiles, only declares things, and every `*_test.pulse` passes |
| Install | `pulse install ./libs/apgar` | use it in this project with `import apgar;` |
| Uninstall | `pulse remove apgar` | takes it out of `pulse_modules/` and `pulse.json` |
| Publish | `pulse publish libs/apgar` | adds this version to the registry so others can `pulse install apgar` |
| Retire | `pulse retire apgar@0.1.0 --reason "wrong 5-minute score" --replacement apgar2` | new installs skip that version |

Rules:

- **A published version never changes.** To fix a library, raise `version` in
  `pulse-lib.json` (for example `0.1.1`) and publish again. `pulse publish` refuses a library
  that fails `pulse lib check`.
- **Retiring doesn't delete.** Projects that pinned a retired version still install it, with
  a warning that shows your reason. `pulse install apgar` picks the newest version that is
  not retired. `pulse retire apgar` (no version) retires the whole library, and
  `pulse retire apgar@0.1.0 --undo` brings a version back. `pulse libs` marks retired libraries.
- **Where it publishes.** `pulse publish` and `pulse retire` write to the folder in
  `PULSE_REGISTRY` if you set one, otherwise to the `registry/` folder of your Pulse
  installation. To share a library with everyone, publish it in your clone of Pulse-Lang and
  commit the `registry/` changes (or send a pull request).

The [Argon agent](AGENT.md) can do all of these steps for you, asking before it installs,
uninstalls, publishes or retires anything.
