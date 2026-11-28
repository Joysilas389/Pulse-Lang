# 20. Modules and libraries

As programs grow, you'll want to split them into several files, and to use code that
other people have written and checked. Pulse has two ways:

- `import "file.pulse";` uses another file of yours: a **module**.
- `import name;` uses an installed **library**, shared by many people.

## Your own modules

Put shared declarations, such as classes, functions, agents and constants, in their own
file. Here is `fever_lib.pulse`:

<!-- file: fever_lib.pulse -->
```pulse
/// Shared by every fever program on the ward.
const MAX_DAILY = 60 mg/kg;

class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
    degC temperature;
}

function bool hasFever(Child c) {
    return c.temperature >= 38 degC;
}

function mg maxDaily(Child c) {
    return c.weight * MAX_DAILY;
}
```

Any program in the same folder can import it:

```pulse
import "fever_lib.pulse";

var c = new Child(name: "Ama", weight: 16 kg, temperature: 38.7 degC);
echo hasFever(c);
echo maxDaily(c);
```

```output
true
960 mg
```

- The path is relative to the importing file, and `.pulse` may be left out:
  `import "fever_lib";`.
- A module may contain only declarations and constants, never statements that do
  something, so importing a file can't secretly print, save or give anything.
- Each file is included once, even if several files import it.
- Errors inside a module are reported with the module's file name and line.

## Libraries

A **library** is a module that someone has published for others: like a Composer package
in PHP or a Maven dependency in Java. Install one from the terminal (or from Argon's
**Libraries** panel):

```sh
pulse libs                 # what's installed and what's available
pulse install fluids       # install a library (also: fluids@1.0.0)
pulse remove fluids
```

Then import it by name, without quotes:

<!-- run: no -->
```pulse
import fluids;
echo maintenance_rate(14 kg);      // 48 mL/h, Holliday-Segar
```

The libraries available today:

| Library | Gives you |
| :--- | :--- |
| `fluids` | maintenance fluids, deficits, WHO dehydration plans A/B/C, Parkland burns fluids, fluid balance |
| `gcs` | Glasgow Coma Scale totals and severity |
| `bmi` | adult body mass index and WHO categories |
| `renal` | eGFR (adults and children), creatinine clearance, CKD and AKI stages |
| `vitals` | NEWS2, qSOFA, SIRS, shock index, normal ranges for children |
| `scores` | GCS, APGAR, CURB-65, CHA2DS2-VASc, HAS-BLED, Wells, Child-Pugh, MELD |
| `dosing` | body surface area, doses by weight or surface, infusion and drip rates |
| `labs` | reference ranges and flags, unit conversion, anion gap, corrected calcium |
| `terminology` | ICD-11, ICD-10, LOINC and SNOMED CT helpers |
| `growth` | WHO z-scores and percentiles, MUAC, SAM and MAM, where to treat SAM |
| `maternal` | due date, gestational age, antenatal checks, pre-eclampsia, Bishop score, partograph, PPH |
| `meds` | dose times, quantities to dispense, high-alert medicines, interactions, reconciliation |
| `oncology` | ECOG, TNM, carboplatin dose, dose banding, RECIST, febrile neutropenia |
| `trials` | studies, eligibility, block randomisation, visit windows, deviations |
| `ecrf` | OpenClinica-style forms, edit checks and queries, locking, CDISC ODM export |
| `safety` | adverse events, CTCAE grades, seriousness, causality, SUSAR deadlines, MedDRA codes |
| `cdisc` | SDTM DM/AE/VS/LB/CM, ADaM ADSL, controlled terms, Dataset-JSON |
| `standardize` | data standardization agents: messy source values to CDISC terms |
| `sequence` | DNA, RNA and protein: complements, GC content, translation, ORFs, motifs, FASTA |
| `genomics` | genome builds, regions, HGVS, coverage, FASTQ and Phred quality |
| `variants` | VCF files, variant types, zygosity, Ti/Tv, Hardy-Weinberg, ACMG classification |
| `pharmacogenomics` | CYP2D6, CYP2C19, CYP2B6, TPMT, DPYD phenotypes and CPIC-style advice |
| `stats` | means, quantiles, distributions, confidence intervals, t, chi-square and Fisher tests, Kaplan-Meier |
| `epi` | risk and odds ratios, diagnostic accuracy, rates, standardisation, epidemiological weeks |
| `hl7` | HL7 v2 messages: header checks, lab results (OBX), acknowledgements |
| `fhir` | FHIR R4 Patient, Observation, Condition and checked Bundles |
| `omop` | OMOP CDM rows and CSV files with standard concepts |
| `openehr` | openEHR archetype IDs and FLAT compositions |
| `dicom` | DICOM header reading and de-identification |
| `dhis2` | DHIS2 periods, value checks and data value sets |

Libraries build on each other instead of repeating each other: `scores` uses `gcs`,
`maternal` uses `vitals`, `oncology` uses `renal`, `dosing` and `labs`, and every statistic
comes from `stats`. Installing a
library installs what it uses, and importing it gives you those functions too. No two
libraries declare the same name, so one program can import them all.

`examples/clinical-tools/` has small working tools built on these libraries: a nutrition
clinic, an antenatal visit, discharge medicines and a pre-chemotherapy check.
`examples/genomics/` reads a FASTA file and a VCF file and turns a pharmacogenomic panel
into prescribing advice, using `variants` and `pharmacogenomics` (which bring in
`genomics` and `sequence`).

Libraries for bioinformatics and health data standards (FHIR, HL7, OMOP, openEHR) are being
built next. `examples/clinical-trial/` runs a whole trial pipeline, from an eCRF to SDTM
Dataset-JSON files.

For example, with `renal` and `labs` installed:

<!-- run: no -->
```pulse
import renal;
import labs;
var egfr = egfr_ckd_epi(1.0 mg/dL, 60, false);
echo ckd_stage(egfr);                       // G2
echo flag_potassium(6.8 mmol/L);            // HH: critically high
echo anion_gap(140 mmol/L, 100 mmol/L, 12 mmol/L);   // 28 mmol/L
```

Each installed library's README appears in Argon's Docs panel. As always, check
clinical formulas against your local guidelines.

## Projects and pulse.json

A **project** is a folder with a `pulse.json` file, made by `pulse new myproject` or
`pulse init`. It records which libraries the project uses:

```json
{ "name": "my-clinic", "version": "0.1.0", "dependencies": { "fluids": "1.0.0" } }
```

Libraries are installed into a `pulse_modules/` folder inside the project. Keep
`pulse.json` in git and leave `pulse_modules/` out: `pulse install` with no name
installs everything `pulse.json` lists.

## Why libraries are safe to install

Installing someone else's code is risky in most languages, because it can do anything on
your computer. Pulse libraries are different:

- A library holds only Pulse code and text files (`.pulse`, `.md`, `.json`, `.csv`,
  `.txt`), never Python, so it can't run hidden programs on your device.
- Before it's installed, it is compiled with every Pulse check: units, privacy and the
  safety cage. A library that would leak patient data doesn't install.
- It may only declare things, not run statements.
- Every file's SHA-256 fingerprint must match the registry's list, so a tampered file is
  refused.

`docs/LIBRARIES.md` explains how to write and publish your own library.

## Try it

1. Move a class and two functions from one of your programs into a module, and import
   it.
2. Run `pulse libs`, then `pulse install bmi`, and use `bmi(70 kg, 175 cm)`.
3. Open the library's README in Argon's Docs panel.

Next: [21. The web and other languages](21-web.md)
