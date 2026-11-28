# ecrf

Electronic case report forms, the way OpenClinica and similar systems work.

```pulse
import ecrf;
var form = Form(oid: "F.VITALS", name: "Vital signs", items: [Item(oid: "I.TEMP", question: "Temperature", kind: "float", low: 34, high: 42, unit: "C"), Item(oid: "I.FEVER", question: "Fever since last visit?", kind: "yesno")]);
var rec = enter(form, "GH01-0001", "SE.DAY7", {"I.TEMP": "43.1", "I.FEVER": "yes"});
echo rec.queries.map(q -> q.describe());
// [[open] I.TEMP: 43.1 C is outside the expected range 34-42: please confirm, [open] I.FEVER: answer Y or N, not "yes"]
echo completeness(form, {"I.TEMP": "38.2"});  // 50 percent
```

## What it offers

- `Form` and `Item` (text, integer, float, date, choice, yesno; ranges and choices)
- `check_item`, `check_form(form, values)`: edit checks that raise `Query` objects; `completeness(form, values)`
- `enter(form, subject, event, values)`: a `CrfRecord` with its queries
- `answer_query`, `close_query`, `advance(record, status)`: data entry → complete → verified → locked; open queries block it
- `entry_differences(form, first, second)`: double data entry
- `odm_metadata(...)`, `odm_clinical_data(...)`: CDISC ODM 1.3.2 XML; `xml_escape`

The XML is well-formed ODM 1.3.2 that systems such as OpenClinica can import; check it against your system's import rules.

## New in 1.1.0

- a hash-chained audit trail on every record (`AuditEntry`): `change_value(record, item, value, user, reason, at)`, `advance_signed`, `unlock(record, user, role, reason, at)` (monitor or data manager only), `audit_trail_valid(record)`; times are UTC ISO 8601 with Z
