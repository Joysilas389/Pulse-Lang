# scores

Common bedside scores, each with its meaning.

```pulse
import scores;
echo gcs_severity(gcs_total(3, 4, 5));                              // moderate
echo curb65(true, 8 mmol/L, 32 breaths/min, 85 mmHg, 55 mmHg, 70);  // 5
echo curb65_advice(3);                                              // high severity: treat in hospital; assess for intensive care at 4 or 5
echo apgar_band(apgar(2, 2, 1, 2, 2));                              // reassuring
echo child_pugh_class(child_pugh(2.5 mg/dL, 3.0 g/dL, 1.8, 2, 1));  // B
echo meld(2.0 mg/dL, 1.5, 1.2 mg/dL, false);                        // 15
```

## What it offers

- `gcs_total`, `gcs_severity`, `airway_at_risk`: from the `gcs` library, which `scores` imports for you
- `apgar(...)`, `apgar_band(total)`
- `curb65(...)`, `curb65_advice(score)`: pneumonia severity
- `cha2ds2_vasc(...)`, `has_bled(...)`: stroke and bleeding risk in atrial fibrillation
- `wells_pe(...)`, `wells_pe_band(score)`, `mcisaac(...)`
- `child_pugh(...)`, `child_pugh_class(points)`, `meld(...)`: liver disease

Check results against your local guidelines before clinical use.
