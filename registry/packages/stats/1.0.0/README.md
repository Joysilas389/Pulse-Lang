# stats

Statistics for clinical data: summaries, distributions, confidence intervals, hypothesis tests, correlation and Kaplan-Meier survival. Every other library that needs a statistic imports it from here.

```pulse
import stats;
List<Number> hb = [7.9, 9.2, 10.4, 11.1, 8.6, 12.0, 9.8];
echo round(mean(hb), 3);                                                  // 9.857
echo round(sd(hb), 3);                                                    // 1.43
echo median(hb);                                                          // 9.8
echo round(normal_quantile(0.975), 4);                                    // 1.96
echo wilson_ci(18, 40, 0.95).text();                                      // 0.45 (0.3071 to 0.6017, Wilson)
echo exact_binomial_ci(0, 25, 0.95).text();                               // 0 (0 to 0.1372, Clopper-Pearson exact)
echo round(fisher_exact(1, 9, 11, 3), 4);                                 // 0.0028
echo round(welch_t_test([5.1, 4.8, 6.0, 5.5], [6.9, 7.4, 6.6, 7.8]), 4);  // 0.0027
var curve = kaplan_meier([6, 6, 6, 7, 10, 13, 16, 22, 23], [true, true, true, false, true, true, true, true, true]);
echo median_survival(curve);                                              // 13
```

## What it offers

- Summaries: `mean`, `variance`, `sd`, `sem`, `quantile` (R type 7), `median`, `iqr`
- Distributions: `normal_cdf`, `normal_quantile`, `t_cdf`, `t_quantile`, `chi_square_cdf`, `chi_square_quantile`, `binomial_cdf`, `beta_quantile`, `incomplete_beta`, `incomplete_gamma`
- Intervals (`Interval` with `estimate`, `lower`, `upper`, `text()`): `wilson_ci`, `exact_binomial_ci` (Clopper-Pearson), `exact_poisson_ci`
- Tests: `welch_t_test`, `chi_square_2x2`, `min_expected_2x2`, `fisher_exact`, `hypergeometric_p`
- Association: `pearson_r`, `linear_fit` (intercept and slope)
- Survival: `kaplan_meier(times, events)` (a list of `SurvivalStep`), `median_survival(curve)`

Results are checked against SciPy to six decimal places. Use `chi_square_2x2` only when `min_expected_2x2` is at least 5; otherwise use `fisher_exact`.
