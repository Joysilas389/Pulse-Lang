# trials

Clinical trial design and conduct.

```pulse
import trials;
var study = Study(id: "MAL301", title: "Artesunate dosing", phase: "Phase 3", sponsor: "University", arms: ["A", "B"], ratio: [1, 1], target: 200);
echo randomisation_list(study, 3, 2026);                          // [A, B, B, A, B, A]
echo subject_id("GH01", 7);                                       // GH01-0007
var day7 = Visit(name: "Day 7", day: 7, early: 1, late: 2);
echo visit_window(date("2026-03-01"), day7);                      // 2026-03-07 (2026-03-06 to 2026-03-09)
echo visit_timing(date("2026-03-01"), day7, date("2026-03-10"));  // late
echo enrolment_progress(50, 200);                                 // 25 percent
```

## What it offers

- `Study` (arms and allocation ratio), `Subject`, `Visit`, `Criterion`, `Deviation`
- `subject_id(site, n)`, `pad(n, width)`, `active_subjects(...)`, `count_in_arm(...)`
- `eligible(criteria, met)`, `failed_criteria(criteria, met)`
- `randomisation_list(study, blocks, seed)`: reproducible permuted blocks; `block_size(study)`
- `visit_date`, `visit_window`, `visit_timing`, `missed_visits`, `next_visit`
- `enrolment_progress(enrolled, target)`, `months_to_target(...)`, `important_deviations(...)`

Data capture is in `ecrf`, adverse events in `safety`, CDISC datasets in `cdisc`.
