# renal

Kidney function for adults and children.

```pulse
import renal;
var egfr = egfr_ckd_epi(1.0 mg/dL, 60, false);
echo round(egfr);                                                  // 86 mL/min
echo ckd_stage(egfr) + ": " + ckd_stage_meaning(ckd_stage(egfr));  // G2: mildly decreased
echo round(egfr_schwartz(110 cm, 0.5 mg/dL));                      // 91 mL/min
echo round(creatinine_clearance(60, 70 kg, 1.0 mg/dL, false));     // 78 mL/min
echo renal_dose_band(25 mL/min);                                   // 10-29
echo aki_stage(1.0 mg/dL, 2.4 mg/dL, 1.4 mg/dL);                   // 2
echo round(creatinine_to_mg_dl(150 umol/L), 2);                    // 1.7 mg/dL
```

## What it offers

- `egfr_ckd_epi(creatinine, age, female)`: adults, CKD-EPI 2021 without race
- `egfr_schwartz(height, creatinine)`: children, bedside Schwartz
- `creatinine_clearance(age, weight, creatinine, female)`: Cockcroft-Gault, for drug labels
- `ckd_stage(egfr)`, `ckd_stage_meaning(stage)`, `albuminuria_stage(acr)`: KDIGO categories
- `aki_stage(baseline, current, rise_48h)`, `aki_stage_urine(output, hours)`: KDIGO AKI stages
- `renal_dose_band(clearance)`: the usual dose-adjustment band
- `creatinine_to_mg_dl`, `creatinine_to_umol_l`: unit conversion (88.4)

Check results against your local guidelines before clinical use.
