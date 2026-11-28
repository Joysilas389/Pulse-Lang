# Privacy rules

Pulse tracks protected health information (PHI) through the whole program. Any program in
which confidential data could reach an output is refused before it runs (`PHILeak`). This page
defines the rules; the functions are in [Privacy, consent and audit](../api/privacy.md) and the
tutorial is [11. Privacy](../guide/11-privacy.md).

## What is confidential

A value is confidential if it comes from:

- a `confidential` field;
- an object whose class has `confidential` fields, or a list or map holding such objects;
- any expression, variable, list, map, text interpolation, argument or return value that
  includes a confidential value;
- an HL7 field from a segment that identifies a person (`PID`, `NK1`, `PV1`, ...);
- an assignment made inside an `if` or `while` whose condition is confidential (an *implicit
  flow*: the result would reveal the condition).

Non-confidential fields of an object, such as `patient.weight`, are not confidential.

The checker follows data through every function call, including recursive ones: a
confidential argument is traced inside the called function, and a leak there is reported where
it happens.

## Outputs

Confidential data may not reach:

- `print`, `echo`, `log`;
- files: `write_text`, `append_text`, `write_json`, `export_fhir`;
- `alert` messages, `throw` messages, `require` messages and `because` reasons;
- referral reasons and handover notes;
- `http_get`/`http_post` addresses, bodies and headers;
- `consult` prompts (data sent to an AI model leaves the program);
- agent functions (they take `Deidentified<C>` only);
- `choose` questions and options;
- the result of an `api function` that is not limited to staff roles;
- a non-confidential field.

Printing inside a branch whose condition is confidential is also refused (implicit flow).

```pulse
class Patient {
    confidential String name;
    confidential String hiv_status;
    int age;
}
var p = new Patient(name: "Ama", hiv_status: "positive", age: 34);
echo p.age;
if (p.hiv_status == "positive") {
    echo "refer to clinic";
}
echo "Patient: " + p.name;
```

```output
example.pulse:9:5: error [PHILeak] print() inside a branch that depends on confidential data
      9 |     echo "refer to clinic";
        |     ^
        = hint: this is an implicit flow: the output reveals the confidential condition
example.pulse:11:18: error [PHILeak] confidential data reaches print()
     11 | echo "Patient: " + p.name;
        |                  ^
        = hint: de-identify or pseudonymize() it first; Pulse will not compile a PHI leak

verification failed: 2 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

## Removing confidentiality

Only these make data safe to output:

| Way | Result |
| :--- | :--- |
| `obj.deidentify()` | a `Deidentified<C>` copy without the confidential fields |
| `pseudonymize(x)` | a keyed, stable code that can't be turned back into `x` |
| `redact(text, names:)` | free text with names, phones, dates and ids removed |
| `declassify(value, reason: "...")` | one value worked out from confidential data, released with a recorded reason |

`declassify` is refused (`PHILeak`) when the reason is not a non-empty text literal, when the
value is a confidential field itself (or a variable initialised from one), or when its type
carries confidential fields. Every use is recorded at compile time and listed by `pulse audit`,
and recorded in the audit log when it runs.

Reading a removed field of a `Deidentified<C>` value is a `PHILeak`.

## Allowed uses

Confidential data can be used freely **inside** the program: compared, combined, stored in
confidential fields, saved with `save()` (records are kept with the program, and can be
encrypted), and shown by `pick(..., show: "name")`, which lets staff find a patient and is
recorded as a view in the audit log.

## Consent

A class with a field `consent: List<Text>` gains consent checks. `has_consent(p, "research")`
tests it, and an agent that uses `consult()` on that patient's data is blocked unless `"ai"` is
in the list.

## Secrets

Passwords and tokens written in the program are refused (`SecretInCode`): a password in a
`scheme://user:password@host` address, or an `Authorization` header with a literal value. Read
them from the environment (`PULSE_DB_PASSWORD`, `PULSE_DB_KEY`) or a file instead.
