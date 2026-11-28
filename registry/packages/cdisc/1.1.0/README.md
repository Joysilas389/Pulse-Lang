# cdisc

CDISC SDTM and ADaM datasets. Uses `trials`, `safety` and `terminology`.

```pulse
import cdisc;
var s = Subject(id: "GH01-0001", site: "GH01", arm: "A", consented: date("2026-03-01"), enrolled: date("2026-03-02"), age: 7, sex: "F");
var dm = dm_dataset();
dm.add(dm_row("MAL301", s, "Artesunate 2.4 mg/kg", "GHA"));
echo dm.rows[0]["USUBJID"];                              // MAL301-GH01-0001
echo check_dataset(dm);                                  // []
echo study_day(date("2026-03-02"), date("2026-03-08"));  // 7
echo lb_loinc("HGB");                                    // 718-7
echo dataset_csv(dm).split("\n")[0];
// STUDYID,DOMAIN,USUBJID,SUBJID,RFSTDTC,SITEID,AGE,AGEU,SEX,ARMCD,ARM,COUNTRY
```

## What it offers

- `Dataset` and `Column`; `dm_dataset`, `ae_dataset`, `vs_dataset`, `lb_dataset`, `cm_dataset`, `adsl_dataset`
- `dm_row(study, subject, arm, country)`, `ae_row(study, event, seq, reference)`, `vs_row(...)`, `lb_row(...)` (with LOINC), `cm_row(...)`, `adsl_row(...)`
- `codelist(name)`: SEX, NY, AGEU, AESEV, OUT, ACN, NRIND, ROUTE, VSTESTCD, LBTESTCD, VSRESU; `vs_test_name`, `lb_test_name`, `lb_loinc`
- `usubjid`, `study_day(reference, on)`, `severity_from_grade`, `nrind(flag)`
- `check_dataset(ds)`: codelists, ISO 8601 dates, numbers, keys, unique sequence numbers
- `dataset_json(ds, study, created)`: CDISC Dataset-JSON 1.1; `dataset_csv(ds)`

The controlled terminology is the commonly used subset; check the current CDISC CT release before a submission. SAS XPT files are not written.

## New in 1.1.0

- `iso_dtc_valid(v)`: complete, partial (`YYYY`, `YYYY-MM`) and timed ISO 8601 values; used by `check_dataset`
- `check_names(ds)`: SDTM names of 1-8 upper-case letters or digits, labels of 40 characters at most
- `CT_VERSION`: the controlled terminology release the codelists come from
