# vitals

Early-warning scores and normal ranges for vital signs.

```pulse
import vitals;
var score = news2(24 breaths/min, 93 percent, false, false, 100 mmHg, 112 bpm, true, 38.6 degC);
echo score.total;                                                                                 // 9
echo score.risk;                                                                                  // high
echo news2_response(score.risk);                                                                  // urgent or emergency response: clinical team with critical-care skills
echo qsofa(24 breaths/min, 95 mmHg, false);                                                       // 2
echo round(shock_index(120 bpm, 100 mmHg), 1);                                                    // 1.2
echo child_heart_rate_flag(2, 170 bpm);                                                           // high
echo imci_fast_breathing(8, 52 breaths/min);                                                      // true
```

## What it offers

- `news2(resp_rate, spo2, scale2, on_oxygen, systolic, pulse, alert, temperature)`: a `News2` object with `total`, `red_score` and `risk`
- `news2_response(risk)`: the response the RCP NEWS2 chart recommends
- `qsofa(...)`, `sirs(...)`: sepsis screening
- `shock_index(heart_rate, systolic)`, `mean_arterial_pressure(systolic, diastolic)`
- `child_heart_rate_low/high(age)`, `child_resp_rate_low/high(age)`, `child_systolic_low/high(age)`: APLS ranges
- `child_heart_rate_flag(age, rate)`, `child_resp_rate_flag(age, rate)`: "low", "normal" or "high"
- `imci_fast_breathing(age_months, resp_rate)`: WHO IMCI cut-offs

Check results against your local guidelines before clinical use.
