# dhis2

Prepare aggregate data for DHIS2: UIDs, period strings, value type checks, duplicate merging and data value set JSON that is safe to send twice.

```pulse
import dhis2;
Date d = date("2026-11-28");
echo period_for(d, "Weekly");              // 2026W48
echo period_for(d, "WeeklySunday");        // 2026SunW47
echo period_for(d, "Quarterly");           // 2026Q4
echo period_type_of("2026SunW47");         // WeeklySunday
echo dhis2_uid_valid("fbfJHSPpUQD");       // true
echo value_fits("0", "INTEGER_POSITIVE");  // false
var vs = [DataValue(data_element: "s46m5MS0hxu", period: "202611", org_unit: "DiszpKrYNg8", value: "12"),
          DataValue(data_element: "s46m5MS0hxu", period: "202611", org_unit: "DiszpKrYNg8", value: "14", comment: "recount")];
echo merge_duplicates(vs).length;          // 1
echo merge_duplicates(vs)[0].value;        // 14
```

## What it offers

- `DataValue` (`key()`), `dhis2_uid_valid`, `generate_uid()` (uses the seeded generator)
- `period_for(date, type)` for Daily, Weekly (ISO), WeeklySunday (epidemiological week from `epi`), Monthly, Quarterly, Yearly; `period_type_of(period)`
- `value_fits(value, value_type)`, `value_problems(v)`
- `merge_duplicates(values)` (the last value wins), `data_value_set_json(data_set, complete_date, values)` (sorted, so the same data gives the same text), `sync_id(payload)` (SHA-256, for spotting a resend)

Many countries report malaria and notifiable diseases by epidemiological week (WeeklySunday), not ISO week. Check the data set's period type in DHIS2.
