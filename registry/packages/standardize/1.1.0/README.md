# standardize

Clinical data standardization agents. Uses `cdisc` for the codelists.

```pulse
import standardize;
echo std_sex("Female");                                                    // F
echo std_date("14-Mar-2024", true);                                        // 2024-03-14
echo std_unit("mmol/l");                                                   // mmol/L
echo std_lb_test("SGPT");                                                  // ALT
echo standardize("VSTESTCD", "BP systolic").describe();                    // VSTESTCD: "BP systolic" -> "SYSBP" by rule
echo mapped_share(standardize_all("ROUTE", ["po", "IV", "per NG tube"]));  // 66.6667 percent
```

## What it offers

- `std_sex`, `std_yes_no`, `std_severity`, `std_outcome`, `std_route`
- `std_date(raw, day_first)`, `date_ambiguous(raw)`: many date styles to ISO 8601
- `std_unit(raw)`, `std_vs_test(raw)`, `std_lb_test(raw)`
- `standardize(target, raw)`, `standardize_all(target, raws)`: a `Mapping` per value; `unmapped(...)`, `mapped_share(...)`
- `StandardizationAgent.propose_term(raw, target)`: asks an AI model for what the rules can't map; blocked unless the answer is in the codelist
- `from_proposal(target, raw, value, reviewer)`: a mapping from a signed-off proposal

Rules run first and give the same answer every time. The agent sees only the raw value, never patient details, must give a reason, and a person signs off its answer. See `examples/clinical-trial/` for the whole pipeline.

## New in 1.1.0

- `clean_site_term(raw)`: control characters removed and 128 characters at most before a value reaches the agent; the agent's prompt frames the value as JSON data, not instructions
- `signed_mapping(target, raw, value, reviewer, date)` and `signoff_valid(m)`: a SHA-256 signature over the sign-off; any later change is detected (`from_proposal` now signs too)
- `std_date` also gives partial `YYYY` and timed `YYYY-MM-DDTHH:MM[:SS]` dates
