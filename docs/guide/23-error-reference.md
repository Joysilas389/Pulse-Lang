# 23. Error reference

Every kind of error Pulse can report, in alphabetical order: what it means, a typical
cause and how to fix it. In the terminal, `pulse explain <Kind>` shows the same help.

**When** says when the error is found: *before* running (verification: nothing runs) or
*while* running (runtime: the program stops at that line). The errors marked *catchable*
can be handled with `try` and `catch` (chapter 10).

| Error | When | Means |
| :--- | :--- | :--- |
| [ArithmeticError](#arithmeticerror) | while, catchable | impossible arithmetic, such as dividing by zero |
| [AssertionFailed](#assertionfailed) | while | an `assert` was false |
| [CodeError](#codeerror) | before | an invalid ICD-10, ICD-11, LOINC or SNOMED CT code |
| [ConstError](#consterror) | before | a constant was changed |
| [DataError](#dataerror) | while, catchable | data from outside couldn't be read into its type |
| [Explainability](#explainability) | before | an agent answer without `because` |
| [FhirError](#fhirerror) | before | a class can't be loaded from FHIR as written |
| [Forbidden](#forbidden) | while (api) | the caller's role isn't allowed |
| [ImportError](#importerror) | before | an import failed |
| [IndexError](#indexerror) | while, catchable | a list position that doesn't exist |
| [KeyError](#keyerror) | while, catchable | a map key that doesn't exist |
| [LimitError](#limiterror) | before | a written value outside a field's `limit` |
| [LoopLimit](#looplimit) | while | a loop that never ends |
| [MissingCase](#missingcase) | before | a switch that forgets an enum value |
| [ModelError](#modelerror) | while, catchable | the AI call failed or gave an unusable answer |
| [NameError](#nameerror) | before | an unknown name |
| [NominalTypeError](#nominaltypeerror) | before | two clinical types mixed up |
| [PHILeak](#phileak) | before | confidential data could reach an output |
| [PhysiologicalLimit](#physiologicallimit) | while | an impossible value, such as a 160 kg child |
| [PrivateAccess](#privateaccess) | before | a private member used from outside |
| [ProtocolError](#protocolerror) | before | a class doesn't keep its protocol's promise |
| [RegexError](#regexerror) | before | an invalid pattern |
| [SafetyCage](#safetycage) | before or while | an AI proposal not safely fenced in |
| [SafetyViolation](#safetyviolation) | while | a `require` failed |
| [SecretInCode](#secretincode) | before | a password written in the program |
| [SyntaxError](#syntaxerror) | before | Pulse can't read the code |
| [Thrown](#thrown) | while, catchable | a `throw` nobody caught |
| [TypeError](#typeerror) | before | a value of the wrong kind |
| [Unauthorized](#unauthorized) | while (api) | an api call without sign-in |
| [UnitError](#uniterror) | before | units of different kinds mixed |

Warnings (`Unused`, `Privacy`, `Explainability`, `Import`) don't stop the program. Read
them anyway: they usually point to a real mistake.

---

### ArithmeticError

Arithmetic that has no answer, such as dividing by zero. **Fix:** check the divisor
first: `if (hours > 0 h) { rate = volume / hours; }`. Catchable.

### AssertionFailed

An `assert` was false, or `assert throws "Kind" { ... }` didn't get that error. Usually in
a test (chapter 19). **Fix:** either the program or the test is wrong; the message says
which assertion.

### CodeError

A clinical code is invalid. ICD-10 and ICD-11 codes have a fixed shape; LOINC and SNOMED
CT codes end with a check digit, so typing mistakes are caught.
**Fix:** check the code. `ICD10("J18.9")`, `ICD11("1F40.0")` (ICD-11 never uses the
letters I or O), `LOINC("8310-5")`, `SNOMED("38341003")`. Codes read from data are a
`DataError` instead.

### ConstError

A `const` was given a new value. **Fix:** if the value really needs to change, make it
a `var`. If not, the code that changes it is the mistake.

### DataError

Data from outside the program, such as a CSV or JSON file, a form, a database or a web
service, couldn't be turned into the declared type: a missing field, `sixteen` where a
number belongs, a wrong unit, or a file that doesn't exist. The message names the file
and row, or the field. **Fix:** correct the data, or `catch` it and handle it.

### Explainability

An agent returned a value without a reason. **Fix:**
`return dose because "15 mg/kg per dose";`, or `return a.value because a.reason;` after
`consult`.

### FhirError

A class can't be loaded from FHIR records: a field has no FHIR source and no default, a
source is unknown, or a field that identifies the patient isn't `confidential`.
**Fix:** add `fhir "<LOINC code>"` or `fhir "Patient.name"` after the field's type, give
it a default, or mark it `confidential`.

### Forbidden

An api call came from a signed-in person whose role isn't in the function's `for` list
(HTTP 403). **Fix:** sign in as a permitted role, or add the role to `for`.

### ImportError

An import failed: the file wasn't found, the library isn't installed, or the imported
file contains statements instead of only declarations. **Fix:** check the path (it's
relative to the importing file), run `pulse install <name>`, or move statements out of
the module.

### IndexError

A list position that doesn't exist, such as `beds[5]` in a list of two. Positions start
at 0. **Fix:** check `beds.length` first. Catchable.

### KeyError

A map key that doesn't exist. **Fix:** check with `map.has(key)`, or use
`map.get(key, default)`. Catchable.

### LimitError

A value written in the program is outside a field's `limit`, such as
`new Child(weight: 160 kg)` with `limit 2 kg .. 80 kg`. **Fix:** correct the value. (A
value worked out while running gives `PhysiologicalLimit` instead.)

### LoopLimit

A loop ran more than ten million times, or event handlers kept triggering each other.
**Fix:** make sure the loop's condition eventually becomes false.

### MissingCase

A `switch` over an enum doesn't handle every value. **Fix:** add the missing `case`, or
a `default -> ...` if "everything else" really should be treated the same.

### ModelError

A `consult` call failed: no internet, no `ANTHROPIC_API_KEY`, the `anthropic` package
isn't installed, or the answer was unusable (a wrong unit, or no reason).
**Fix:** check the key and connection, or practise with
`pulse run --mock answers.json file.pulse`. Catchable.

### NameError

A name Pulse doesn't know: a variable, field, function, class or department, usually a
typo or a variable used before it is made. **Fix:** the hint suggests the closest name.

### NominalTypeError

Two values with the same unit but different clinical meanings were mixed, such as a
`SystolicBP` and a `DiastolicBP`. **Fix:** use the right one. If you really mean to treat
both as plain pressures, convert them with `.to(mmHg)`.

### PHILeak

Confidential data could reach an output: the screen, a file, a log, an alert, the web, an
AI model, an api reply without roles, or a non-confidential field. It's also reported when
output happens inside an `if` that depends on confidential data.
**Fix:** use `.deidentify()`, `pseudonymize(...)` or `redact(...)` first, or leave the
confidential value out. Chapter 11.

### PhysiologicalLimit

While running, a field was given a value outside its `limit`, from a calculation, file,
form or AI. The program stops rather than store an impossible clinical value. Not
catchable. **Fix:** find where the value came from; it's often a unit slip or a typing
error in data.

### PrivateAccess

A `private` or `protected` field or function was used from outside its class.
**Fix:** use one of the class's public functions instead.

### ProtocolError

A class or agent says it `follows` (implements) a protocol but is missing one of its
functions, or has one with different parameter or return types. **Fix:** add the function
exactly as the protocol declares it.

### RegexError

A pattern for `matches`, `find_all` or `replace_all` is invalid, such as an unclosed `[`
or `(`. **Fix:** close it, or put a backslash before special characters: `\.` for a dot.

### SafetyCage

An AI agent's output isn't safely fenced in. Before running: an agent function without a
matching `constraint`, `consult` outside an agent, or a sign-off role that isn't allowed.
While running: signing off a blocked proposal, giving one that isn't approved, giving one
twice, or a sign-off by a role that isn't allowed. Not catchable. **Fix:** chapter 15.

### SafetyViolation

A `require cond else "reason"` failed while running. Not catchable. **Fix:** the
`reason` says what was wrong with the data.

### SecretInCode

A password is written inside an address in the program, such as
`records("postgres://pulse:secret@host/ward")`. Anyone who can read the code could read
it. **Fix:** remove it and set it in the terminal: `export PULSE_DB_PASSWORD='...'`.

### SyntaxError

Pulse couldn't read the code: something is missing or in the wrong place, such as a
missing `)` or `}`, or a reserved word used as a name. **Fix:** look at the marked spot
and the line before it.

### Thrown

A `throw "message"` that no `catch` handled. **Fix:** wrap the call in `try { ... }
catch (e) { ... }`, or fix whatever made it throw.

### TypeError

A value of the wrong kind: text where a number belongs, a condition that isn't a `Bool`,
a missing argument, a function that doesn't return on every path, or an invalid date.
**Fix:** the message says what was expected and what was found.

### Unauthorized

An api call that needs sign-in came without valid `X-Pulse-User` and `X-Pulse-Pin`
headers (HTTP 401). **Fix:** send the name and PIN of someone in the staff file.

### UnitError

Units of different kinds were mixed: `mg + mL`, a height where a weight is expected,
comparing a dose with a bare number, or `sqrt` of something with no sensible unit.
**Fix:** check the formula. Units of the same kind (mg, g, mcg) convert by themselves,
and `.to(unit)` converts on purpose. Chapter 3.

Next: [24. Cheat sheet](24-cheat-sheet.md)
