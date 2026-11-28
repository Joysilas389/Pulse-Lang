# labs

Lab results: flags against reference ranges, unit conversion and derived values.

```pulse
import labs;
echo flag_potassium(6.8 mmol/L);                                 // HH
echo flag_meaning(flag_potassium(6.8 mmol/L));                   // critically high: act now
echo lab_flag("Haemoglobin", 9.1, "g/dL", 12, 15.5).describe();  // Haemoglobin 9.1 g/dL (12-15.5) L
echo anaemia_severity(9.1 g/dL, "woman");                        // moderate
echo round(glucose_to_mmol(126 mg/dL), 1);                       // 7 mmol/L
echo round(hba1c_to_ifcc(7 percent));                            // 53
echo anion_gap(140 mmol/L, 100 mmol/L, 12 mmol/L);               // 28 mmol/L
echo round(corrected_calcium(2.0 mmol/L, 28 g/L), 2);            // 2.24 mmol/L
```

## What it offers

- `flag(value, low, high)`, `flag_critical(...)`, `flag_meaning(flag)`, `is_critical(flag)`
- `lab_flag(analyte, value, unit, low, high)`: a `LabFlag` object with `describe()`
- `flag_sodium`, `flag_potassium`, `flag_glucose`, `flag_calcium`, `flag_haemoglobin`, `flag_wbc`, `flag_platelets`, `flag_inr` and more: adult ranges
- `anaemia_severity(hb, group)`: WHO grades for children, women, pregnancy and men
- `anc(wbc, neutrophils)`, `neutropenia(anc)`
- `glucose_to_mmol`, `cholesterol_to_mmol`, `bun_to_urea`, `bilirubin_to_umol`, `mass_to_molar(value, molar_mass)` and the reverse conversions
- `hba1c_to_ifcc`, `hba1c_to_dcct`, `estimated_average_glucose`, `hba1c_category`
- Creatinine conversion and eGFR are in the `renal` library
- `anion_gap`, `corrected_calcium`, `corrected_sodium`, `calculated_osmolality`, `ldl_friedewald`, `urea_creatinine_ratio`

Reference ranges differ between laboratories. When the report prints a range, use `flag(value, low, high)` with it.

Check results against your local guidelines before clinical use.
