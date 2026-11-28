# Privacy, consent and audit

Pulse tracks confidential data through the whole program and refuses, before it runs, any
program in which confidential data could reach an output. The rules are described in
[Privacy rules](../reference/privacy.md); this page lists the functions.

| Function | Summary |
| :--- | :--- |
| [`.deidentify()`](#deidentify) | a copy of an object without its confidential fields |
| [`pseudonymize`](#pseudonymize) | a stable code for a value that can't be turned back |
| [`redact`](clinical-text.md#redact) | free text without names, phones, dates and ids |
| [`declassify`](#declassify) | release a value computed from confidential data, with a reason |
| [`has_consent`](#has_consent) | whether a patient consented to a purpose |
| [`same_patient`](#same_patient) | whether two records are the same patient, without saying who |
| [`audit_log`](#audit_log) | show the audit log |
| [`verify_audit`](#verify_audit) | check that the audit log has not been changed |

**Outputs** (where confidential data may not go): `print`, `echo`, `log`, files, alerts,
`http_get`/`http_post`, `consult` prompts, api results, and question text in `choose`.

---

## deidentify

```text
obj.deidentify(standard: HIPAA_SAFE_HARBOR | GDPR = HIPAA_SAFE_HARBOR) -> Deidentified<Class>
```

A copy of the object without its confidential fields. Its type is `Deidentified<Class>`, which
is what agent functions take, so only de-identified data can reach an agent. Reading a
removed field is a `PHILeak` before the program runs.

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}
var c = new Child(name: "Abena Owusu", age: 4, weight: 16 kg);
var d = c.deidentify();
echo d;
echo d.weight;
```

```output
Deidentified<Child>(age: 4, weight: 16 kg)
16 kg
```

## pseudonymize

```text
pseudonymize(value) -> Text
```

A stable code for `value`: the same value always gives the same code, so records can be
linked, but the code can't be turned back into the value. It is a keyed HMAC-SHA256 whose
key is kept outside the program. The result is not confidential.

```pulse
class Patient {
    confidential String mrn;
}
var a = new Patient(mrn: "KBTH-001234");
var b = new Patient(mrn: "KBTH-001234");
echo pseudonymize(a.mrn) == pseudonymize(b.mrn);
echo pseudonymize(a.mrn).length > 0;
```

```output
true
true
```

## declassify

```text
declassify(value, reason: Text) -> value
```

Releases a value **computed** from confidential data (such as a dose worked out from a
genotype) so it can be shown. The reason is recorded in the audit log. A confidential value
itself, or an object with confidential fields, can't be released.

**Errors**

- `PHILeak` (before running): `value` is a confidential field itself, or an object with
  confidential fields; or `reason` is missing.

```pulse
class Patient {
    confidential String genotype;
}
var p = new Patient(genotype: "CYP2C19*2/*2");
mg dose = p.genotype.contains("*2/*2") ? 0 mg : 75 mg;
echo declassify(dose, reason: "clopidogrel dose for the ward chart");
```

```output
0 mg
```

## has_consent

```text
has_consent(record, purpose: Text) -> Bool
```

Whether the record's `consent` field (a `List<Text>`) contains `purpose`. A class with a
`consent` field also blocks `consult()` on its data unless `"ai"` is in the list.

**Errors**

- `TypeError` (before running): the class has no `consent: List<Text>` field.

```pulse
class Patient {
    confidential String name;
    List<Text> consent;
}
var p = new Patient(name: "Ama", consent: ["treatment", "research"]);
echo has_consent(p, "research");
echo has_consent(p, "ai");
```

```output
true
false
```

## same_patient

```text
same_patient(a, b) -> Bool
```

Whether two records belong to the same patient, comparing their FHIR patient references,
without revealing who the patient is. Used to match, for example, a claim with a dose.

## audit_log

```text
audit_log() -> None
```

Prints the audit log of this run: every proposal, sign-off, dose, record view, file write,
web request, random number and declassification, in order. Confidential values appear as
`<redacted>`. With `records()` open, the log is also saved in the database.

## verify_audit

```text
verify_audit() -> Bool
```

Each audit entry holds a SHA-256 hash of the one before it, so the log is a chain. Changing,
removing or reordering an entry breaks the chain. `verify_audit()` checks it.

```pulse
var x = round(16 kg * 15 mg/kg);
echo verify_audit();
```

```output
true
```
