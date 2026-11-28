# epi

Epidemiology: 2x2 tables, risk and odds ratios, diagnostic accuracy, rates, standardisation and epidemiological weeks. It imports `stats` for every interval and test.

```pulse
import epi;
var t = table(30, 70, 10, 90);
echo risk_ratio(t, false, 0.95).text();              // 3 (1.5508 to 5.8033, Katz log)
echo odds_ratio(t, false, 0.95).text();              // 3.8571 (1.7666 to 8.4216, Woolf)
echo nnt(risk_difference(t, 0.95).estimate);         // 5
var rdt = diagnostic(90, 15, 10, 185);
echo sensitivity(rdt, 0.95).text();                  // 0.9 (0.8256 to 0.9448, Wilson)
echo round(ppv(rdt), 3);                             // 0.857
echo round(ppv_at_prevalence(0.9, 0.925, 0.02), 3);  // 0.197
echo incidence_rate(12, 480, 1000, 0.95).text();     // 25 (12.9179 to 43.67, exact Poisson)
echo epi_week(date("2026-11-28"));                   // [2026, 47]
echo iso_week(date("2026-11-28"));                   // [2026, 48]
```

## What it offers

- `Table2x2` (`a`, `b` exposed; `c`, `d` unexposed), `table(a, b, c, d)`, `cells(t, correction)` (Haldane-Anscombe 0.5 when a cell is zero)
- `risk_ratio` (Katz log interval), `odds_ratio` (Woolf), `risk_difference`, `nnt`, `association_p` (Fisher when expected counts are small, chi-square otherwise)
- `Diagnostic`, `diagnostic(tp, fp, fn_, tn)`, `sensitivity`, `specificity` (Wilson intervals), `ppv`, `npv`, `lr_positive`, `lr_negative`, `ppv_at_prevalence`
- `incidence_rate(events, person_time, per, level)`, `proportion`, `smr`, `vaccine_effectiveness`, `direct_standardized_rate`
- `iso_weekday`, `iso_week` (Monday start), `epi_week` (MMWR, Sunday start), `epi_week_start(year, week)`

ISO weeks and epidemiological weeks differ by a day and sometimes by a week number, so check which one your surveillance system expects.
