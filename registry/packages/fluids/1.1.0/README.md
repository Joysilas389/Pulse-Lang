# fluids

Fluids for children and adults.

```pulse
import fluids;
echo maintenance_rate(14 kg);                                           // 48 mL/h
echo deficit(10 kg, 5 percent);                                         // 500 mL
echo dehydration_level(true, true, false, false, false, false, false);  // severe
echo dehydration_plan("severe", 8 kg, 9).describe();
// Plan C (IV Ringer's lactate): 240 mL over 1 h, then 560 mL over 5 h
echo parkland(70 kg, 20 percent).describe();
// Plan Parkland (IV Hartmann's or Ringer's lactate): 2800 mL over 8 h, then 2800 mL over 16 h
echo urine_output_rate(140 mL, 70 kg, 4 h);                             // 0.5 mL/kg/h
```

## What it offers

- `maintenance_rate(weight)`, `maintenance_rate_capped(weight, cap)`, `maintenance_daily(weight)`: Holliday-Segar
- `deficit(weight, dehydration)`
- `dehydration_level(...)`, `dehydration_plan(level, weight, age_months)`: WHO assessment and plans A, B and C, as a `FluidPlan`
- `ors_after_stool(age_months)`, `bolus(weight, per_kg)`
- `parkland(weight, tbsa)`: burns fluids as a `FluidPlan`
- `urine_output_rate(volume, weight, time)`, `fluid_balance(inputs, outputs)`

AKI staging from urine output is in the `renal` library.

Check results against your local guidelines before clinical use.
