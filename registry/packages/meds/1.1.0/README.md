# meds

Medicines: orders, dispensing and safety checks. Builds on ehr's `MedicationOrder`.

```pulse
import meds;
echo dose_times("TDS", 6);                                 // [06:00, 14:00, 22:00]
echo doses_per_day("QDS");                                 // 4
echo interaction("warfarin", "fluconazole").describe();
// warfarin + fluconazole (major): INR rises: more bleeding
echo is_high_alert("potassium chloride");                  // true
echo stopped(["metformin", "amlodipine"], ["metformin"]);  // [amlodipine]
var o = MedicationOrder(patient: "rec-1", drug: "amoxicillin", dose: 500 mg, route: "oral", every: 8 hours, start: date("2026-03-01"), days: 5);
echo tablets_to_dispense(o, 250 mg);                       // 30
echo liquid_to_dispense(o, 50 mg/mL);                      // 150 mL
```

## What it offers

- `dose_interval(frequency)`, `doses_per_day(frequency)`, `dose_times(frequency, first_hour)`: OD, BD, TDS, QDS, Q4H to Q12H, nocte, weekly
- `order_doses_per_day(order)`, `order_active_on(order, day)`, `order_last_day(order)`
- `tablets_per_dose(dose, strength)`, `tablets_to_dispense(order, strength)`, `liquid_to_dispense(order, concentration)`, `bottles_needed(volume, bottle)`, `best_strength(dose, strengths)`
- `is_high_alert(drug)`
- `interaction(a, b)`, `interactions_in(drugs)`: an `Interaction` with `severity`, `effect` and `describe()`
- `started(before, after)`, `stopped(before, after)`, `continued(before, after)`: reconciliation

Allergy checks are ehr's `is_allergic()`; dose arithmetic is in `dosing`. The interaction table is a small starter set of serious interactions, not a complete reference: "none" does not prove a pair is safe.

Check results against your local guidelines before clinical use.

## New in 1.1.0

- `interaction_report(drugs)` gives an `InteractionReport`: the pairs found, how many medicines were checked, the table version and `exhaustive: false`, so an empty result never reads as "safe"
