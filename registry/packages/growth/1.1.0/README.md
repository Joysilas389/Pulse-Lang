# growth

Child growth and nutrition.

```pulse
import growth;
echo round(zscore_who(2.5, 0.3487, 3.3464, 0.14602), 2);           // -1.9
echo round(percentile(-1.9), 1);                                   // 2.9
echo wasting(-3.2);                                                // severe wasting
echo muac_colour(118 mm);                                          // yellow
echo acute_malnutrition(-1.5, 130 mm, true);                       // SAM
echo sam_care(true, false, false);                                 // outpatient therapeutic programme (RUTF at home, weekly review)
echo assess_child(18, -2.4, -1.2, -1.8, 121 mm, false).summary();
// MAM: wasting moderate wasting, stunting normal, underweight normal. Moderate acute malnutrition: supplementary feeding and review in 2 weeks.
```

## What it offers

- `who_table(text)`, `lms_at(table, age)`, `zscore_from_table(table, age, x, weight_based)`: z-scores from WHO's published LMS tables
- `zscore_lms`, `zscore_who` (with WHO's adjustment beyond ±3), `value_at_z`, `percentile(z)`
- `wasting(whz)`, `stunting(haz)`, `underweight(waz)`, `bmi_for_age(baz)`: WHO categories
- `muac_child(muac)`, `muac_colour(muac)`, `muac_adult_low(muac)`
- `acute_malnutrition(whz, muac, oedema)`, `sam_care(appetite, complications, severe_oedema)`, `weight_gain_velocity(...)`
- `assess_child(...)`: a `GrowthAssessment` with `summary()` and `needs_referral()`
- `expected_weight(age_months)` (APLS), `mid_parental_height(father, mother, boy)`

WHO tables are not bundled: download the z-score tables from the WHO Child Growth Standards pages, read one with `read_text()` and pass it to `who_table()`. Adult BMI is in the `bmi` library.

Check results against your local guidelines before clinical use.

## New in 1.1.0

- `who_table` now fails loudly on damaged files (non-numbers, ages out of order, impossible L, M, S); `who_table_checked(content, sha256)`
- `length_for_tables(measured, age_days, standing)`: the WHO 0.7 cm rule, from age in exact days (`age_days(born, on: visit)`)
