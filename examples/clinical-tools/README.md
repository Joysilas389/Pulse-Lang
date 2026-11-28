# Clinical tools built on Pulse libraries

Small working tools that show how the clinical care libraries fit together. Run
`pulse install` once in this folder to install the libraries listed in `pulse.json`.

| Tool | Libraries | What it does |
| :--- | :--- | :--- |
| `nutrition_clinic.pulse` | growth, fluids | screens children for SAM, MAM and stunting, decides where to treat SAM, plans ORS; offers `screen()` as an api function |
| `antenatal_visit.pulse` | maternal (uses vitals) | gestational age, due date, next WHO contact and the checks at each visit |
| `discharge_meds.pulse` | meds (uses ehr) | reconciliation, interactions, high-alert medicines, dose times and quantities |
| `chemo_check.pulse` | oncology (uses renal, dosing, labs) | fitness, febrile neutropenia, carboplatin dose with banding, cycle dates |

Teaching examples only: not validated for clinical use.
