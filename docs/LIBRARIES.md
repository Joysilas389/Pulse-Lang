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
| `fluids` | Holliday-Segar maintenance fluids (`maintenance_rate`, `maintenance_rate_capped`, `maintenance_daily`) and `deficit(weight, dehydration)` |
| `gcs` | Glasgow Coma Scale: `gcs_total(eye, verbal, motor)`, `gcs_severity(total)`, `airway_at_risk(total)` |
| `bmi` | Adult body mass index: `bmi(weight, height)`, `bmi_category(value)` (WHO bands; not for children) |
| `renal` | eGFR (CKD-EPI 2021, bedside Schwartz), Cockcroft-Gault, KDIGO CKD, albuminuria and AKI stages, renal dose bands |
| `vitals` | NEWS2 and its response, qSOFA, SIRS, shock index, MAP, APLS normal ranges for children, IMCI fast breathing |
| `scores` | GCS, APGAR, CURB-65, CHA2DS2-VASc, HAS-BLED, Wells PE, McIsaac, Child-Pugh, MELD |
| `dosing` | body surface area, ideal and adjusted body weight, dose by weight or surface with ceilings, renal adjustment, volumes, infusion and drip rates, dilutions |
| `labs` | reference ranges with L/H/LL/HH flags, WHO anaemia grades, conventional/SI unit conversion, HbA1c, anion gap, corrected calcium and sodium, osmolality, LDL |
| `terminology` | ICD-11 and ICD-10 chapters, ICD-11 stems and extension codes, an ICD-10 to ICD-11 starter map, LOINC and SNOMED CT check digits and common codes |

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

```
apgar/
  pulse-lib.json
  apgar.pulse
  apgar_test.pulse
  README.md
```

```json
{ "name": "apgar", "version": "1.0.0", "description": "Apgar score at 1 and 5 minutes",
  "main": "apgar.pulse", "files": ["apgar.pulse", "apgar_test.pulse", "README.md"], "dependencies": {} }
```

Test it with `pulse test apgar/apgar_test.pulse` (the test file does `import "apgar.pulse";`)
and install it into a project with `pulse install ./apgar`.

To publish it in the Pulse registry, copy the folder to `registry/packages/apgar/1.0.0/`,
run `python -c "from pulse.packages import build_index; build_index('registry')"` and commit.
