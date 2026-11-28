# oncology

Oncology aids. Uses `renal` (creatinine clearance), `dosing` (body surface area) and `labs` (ANC).

```pulse
import oncology;
echo ecog_meaning(2);                                          // up and about more than half the day, able to self-care, unable to work
echo parse_tnm("pT2 N1 M0").node_positive();                   // true
echo round(carboplatin_dose(5, 60, 70 kg, 1.0 mg/dL, false));  // 514 mg
echo reduced_dose(500 mg, 20 percent);                         // 400 mg
echo recist_response(100 mm, 100 mm, 65 mm, false);            // PR
echo febrile_neutropenia(38.4 degC, 1.2, 30 percent);          // true
```

## What it offers

- `ecog_meaning(ecog)`, `karnofsky_to_ecog(score)`, `fit_for_chemotherapy(ecog)`
- `parse_tnm(text)`: a `TNM` with `t`, `n`, `m`, `prefix`, `metastatic()`, `node_positive()`, `text()`
- `carboplatin_dose(auc, age, weight, creatinine, female)`: Calvert, GFR capped at 125 mL/min
- `capped_bsa(height, weight, cap)`, `reduced_dose(dose, reduction)`, `band_dose(dose, bands)`
- `anthracycline_check(cumulative, limit)`, `cycle_dates(start, interval, cycles)`
- `recist_response(baseline, nadir, current, new_lesions)`, `febrile_neutropenia(temperature, wbc, neutrophils)`

Adverse-event grading (CTCAE) will be in the `safety` library. Chemotherapy is prescribed and checked under local protocols.

Check results against your local guidelines before clinical use.

## New in 1.1.0

- `calvert_dose(auc, gfr, cap_at_125)` for measured or estimated GFR; `carboplatin_warnings(age, height, weight, creatinine, female)` (creatinine below 0.7, obesity, GFR above 125)
- RECIST 1.1 in full: `recist_node_normal`, `recist_target_sum`, `recist_target_response` (lymph nodes), `recist_overall(target, non_target, new_lesions)`
