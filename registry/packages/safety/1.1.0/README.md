# safety

Safety and pharmacovigilance in trials.

```pulse
import safety;
var ae = AdverseEvent(subject: "GH01-0007", term: "Seizure", start: date("2026-03-12"), grade: 4, serious_criteria: ["life-threatening"], causality: "possible", expected: false);
echo ae.describe();                           // Seizure: grade 4 (life-threatening), serious, possible
echo is_susar(ae);                            // true
echo susar_deadline(ae, date("2026-03-13"));  // 2026-03-20
echo ctcae_neutrophils(0.8, 2.0);             // 3
echo ctcae_fever(39.5 degC, 6 hours);         // 2
```

## What it offers

- `AdverseEvent` (grade, seriousness criteria, causality, expectedness, outcome, MedDRA coding)
- `ctcae_meaning(grade)`, `ctcae_neutrophils`, `ctcae_platelets`, `ctcae_anaemia`, `ctcae_fever`, `ctcae_transaminase`, `ctcae_creatinine`, `ctcae_diarrhoea`, `worst_grade`
- `seriousness_criteria()` (ICH E2A), `valid_criteria`, `causality_categories()` (WHO-UMC), `related(causality)`
- `is_susar(event)`, `susar_deadline(event, aware)` (7 or 15 days), `sae_report_deadline(aware)` (24 hours)
- `MeddraCoding`, `meddra_code_valid(code)`, `coded(event)`, `uncoded(events)`
- `incidence(...)`, `rate_per_100_patient_years(...)`, `subjects_with(events)`

MedDRA is licensed by the MSSO: this library checks MedDRA codes and carries the codes and names from your own licensed dictionary, and holds no MedDRA terms. CTCAE v5.0 is published free by the US National Cancer Institute. The clinical neutropenia categories used at the bedside are in `labs`; CTCAE grades here are for trial reporting.

## New in 1.1.0

- `incidence` and `rate_per_100_patient_years` now come from the epi library (imported), so the formulas live in one place; `incidence_rate` and `proportion` there also give exact intervals.
