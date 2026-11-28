# maternal

Maternal and newborn care. Uses `vitals` for the shock index.

```pulse
import maternal;
echo edd_from_lmp(date("2026-01-01"));                                       // 2026-10-08
echo ga_text(gestational_age_days(date("2026-01-01"), date("2026-08-18")));  // 32+5
echo term_category(36);                                                      // moderate to late preterm
echo next_anc_contact(27);                                                   // 30
echo hypertension_in_pregnancy(162 mmHg, 100 mmHg, 34, true, false);         // severe hypertension: pre-eclampsia
echo bishop_score(4 cm, 70 percent, 0, 2, 2);                                // 10
echo partograph_zone(4 cm, 6, 6 cm);                                         // alert
echo obstetric_shock(120 bpm, 90 mmHg);                                      // warning
echo anc_visit(32, 118 mmHg, 76 mmHg, false, 31 cm, 145 bpm).report();       // 32 weeks: no problems found
```

## What it offers

- `edd_from_lmp(lmp)`, `gestational_age_days(lmp, on)`, `gestational_age_from_crl(crl)`, `ga_text(days)`
- `trimester(weeks)`, `term_category(weeks)`, `next_anc_contact(weeks)` (WHO 2016), `fundal_height_fits(sfh, weeks)`
- `hypertension_in_pregnancy(...)`, `mgso4_check(resp_rate, reflexes, urine_4h)`
- `bishop_score(...)`, `cervix_favourable(score)`, `partograph_zone(start, hours, dilation)`, `fetal_heart_rate_flag(rate)`
- `pph(blood_loss, caesarean)`, `obstetric_shock(heart_rate, systolic)`, `birth_weight_category(weight)`
- `anc_visit(...)`: an `AncVisit` with its `alerts`, `ok()` and `report()`

APGAR is in the `scores` library.

Check results against your local guidelines before clinical use.

## New in 1.1.0

- `gestational_age_days` refuses more than 45 weeks; `dating_method(lmp_ga_days, us_ga_days)` and `best_gestational_age` follow ACOG Committee Opinion 700
