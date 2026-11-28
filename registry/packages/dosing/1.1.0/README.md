# dosing

Dose and infusion arithmetic, with units checked at every step.

```pulse
import dosing;
echo round(bsa_mosteller(110 cm, 18 kg), 2);                          // 0.74 m^2
echo dose_by_weight(18 kg, 15 mg/kg, 1000 mg);                        // 270 mg
echo round_down_to(275 mg, 50 mg);                                    // 250 mg
echo volume_for_dose(250 mg, 50 mg/mL);                               // 5 mL
echo round(infusion_rate_per_kg(5 mcg/kg/min, 20 kg, 1.6 mg/mL), 2);  // 3.75 mL/hours
echo round(drops_per_minute(1000 mL, 8 hours, 20));                   // 42
```

## What it offers

- `bsa_mosteller(height, weight)`, `bsa_dubois(height, weight)`
- `ideal_body_weight(height, female)`, `adjusted_body_weight(height, actual, female)`
- `dose_by_weight(weight, rate, ceiling)`, `dose_by_surface(surface, rate, ceiling)`
- `round_down_to(dose, step)`, `divided_dose(daily, times)`, `within_daily_max(dose, times, max)`
- `renal_adjusted_dose(dose, clearance, threshold, fraction)`
- `volume_for_dose(dose, concentration)`, `concentration_of(dose, volume)`, `stock_volume(stock, target, final)`
- `infusion_rate(...)`, `infusion_rate_per_kg(...)`, `dose_from_rate(...)`, `drops_per_minute(volume, time, drop_factor)`

Check results against your local guidelines before clinical use.

## New in 1.1.0

- `check_weight(weight)`: 0.3-350 kg, used by `dose_by_weight`; `dose_by_surface` checks 0.1-3.5 m^2
- rounding modes: `round_down_to` (doses with a ceiling), `round_volume_down_to` (syringe markings), `round_to_step` (nearest), `round_half_even` (lab values, z-scores)
