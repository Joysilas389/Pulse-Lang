# Pulse (v1.10 prototype)

![tests](https://github.com/Joysilas389/Pulse-Lang/actions/workflows/tests.yml/badge.svg)

A first runnable implementation of the Pulse blueprint: a lexer, parser, static
**verification engine** and tree-walking interpreter, written in plain Python 3.10+
with no dependencies.

## Learn Pulse

**[The Pulse guide](docs/guide/00-start-here.md)** teaches the whole language from the first line, in 25
chapters, with runnable medical examples (every example is run automatically by the test suite). It is
also in Argon's Docs panel, where each example has **Copy** and **Try it** buttons.

## Install

Pulse needs only Python 3.10 or newer. It has no other dependencies and works on Termux (Android).

```sh
# Termux: pkg install python git
git clone https://github.com/Joysilas389/Pulse-Lang.git
cd Pulse-Lang
sh install.sh            # adds a `pulse` command (Termux: $PREFIX/bin, else ~/.local/bin)
```

Or with pip: `pip install .`

### Using a real AI model (optional)

`consult()` calls Claude through the Anthropic SDK. Everything else works without it.

```sh
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...      # from console.anthropic.com
pulse run examples/ai/05_ai_dosing.pulse
```

To practise without a key or internet: `pulse run --mock examples/ai/05_answers.json examples/ai/05_ai_dosing.pulse`.
Settings: `PULSE_MODEL` (default `claude-opus-5-5`), `PULSE_EFFORT` (default `medium`).
If a safety classifier declines a request, the API retries it on a fallback model automatically.

## Use

Call Pulse from PHP or Java:

```sh
pulse serve examples/api/fever_api.pulse --staff examples/api/staff.csv
php examples/api/client.php        # in a second terminal
```

```sh
pulse new my_agent                     # start a project with a starter program
pulse run my_agent/main.pulse          # verify, then execute
pulse check examples/02_privacy.pulse  # verify only
pulse app examples/fever/fever_app.pulse --mock examples/fever/app_answers.json
                                       # run as a web page: open http://127.0.0.1:8000
pulse app examples/ehr/ward.pulse --staff examples/ehr/staff.csv --mock examples/ehr/answers.json
                                       # the mini EHR; sign in as Akua Mensah, PIN 1234
sh run_demo.sh                         # every example, passing and failing
pulse explain PHILeak                  # what an error means and how to fix it
python3 -m unittest discover -s tests  # test suite
```

A program that fails verification is never executed (exit code 1). A runtime
safety stop, such as a physiological limit or an unsigned proposal, exits with code 2.

## What works

| Blueprint feature | Status in this prototype |
| :--- | :--- |
| Dot-notation OOP (`class`, `inherits`, `action`, `self`) | Working |
| Compile-time dimensional units (`kg * mg/kg -> mg`, `mg/mL`, `mmol/L`, `mmHg`, `bpm`, `IU`, ...) | Working, with automatic conversion within a dimension (`0.5 g + 250 mg`) |
| Nominal clinical types (`type SystolicBP = mmHg`) | Working. `SystolicBP > DiastolicBP` is rejected; `.to(mmHg)` is the explicit escape hatch |
| Physiological `limit`s on fields | Checked at compile time for literals and at runtime for computed values |
| `confidential` PHI taint tracking | Working: direct, through variables, lists, loops, function parameters and return values, methods, inheritance/upcasts, and implicit flows (`if p.hiv_status { print(...) }`) |
| `.deidentify(standard: ...)`, `Deidentified<T>` | Working (removes `confidential` fields; reading one afterwards is a compile error) |
| `pseudonymize(x)` | Keyed HMAC-SHA256 token; set `PULSE_PSEUDONYM_KEY` |
| `agent` + `constraint` safety cage | Working: agents only accept de-identified data, every output must carry `because "..."` (reasoning trace), every output type must be guarded by a constraint, failing constraints block the proposal |
| Human-in-the-loop sign-off | `signoff(p, by: "...")` then `administer(p)`; a blocked or unsigned proposal is refused |
| Hash-chained audit log | Every field update, de-identification, proposal, sign-off and administration is recorded; `audit_log()`, `verify_audit()` |
| `require cond else "reason"` | Runtime assertion outside agents; a constraint rule inside them |
| String interpolation `"Dose: {dose}"` | Working; PHI taint flows through it |
| `Map<K, V>`, `while`, `break`, `continue` | Working |
| `import "file.pulse"` | Working: shares declarations across files, with errors shown in the right file |
| AI-backed agents: `consult(prompt, expect: mg)` | Working: asks Claude, gets a typed answer with a reason, which still has to pass constraints and sign-off. Prompts cannot contain PHI |
| Context-aware constraints | A constraint can see the agent's inputs, e.g. cap fluids at 30 mL/kg of *this* patient's weight |
| Flagship example: sepsis early warning | `examples/sepsis/`: NEWS2 + qSOFA scoring, trend alerts, an AI fluid-bolus agent in the safety cage |
| Multi-specialist review | `review` blocks, `object "reason"`, `panel(...)`: specialists check each other's proposals; any objection opens a Conflict only a named clinician can `resolve` (`examples/heart_failure/`) |
| Beginner tutorial agent | `examples/fever/fever.pulse`: a child fever assistant written step by step (class, deidentify, action, agent, constraint, signoff, consult) |
| Dose schedules (v0.6) | `wait(6 hours)`, `now()`; constraints can use `doses_given(c, within: 4 hours)` and `total_given(c, within: 24 hours)`, so "every 4 hours, at most 4 a day" is enforced |
| Data from files (v0.6) | `load(Child, from: "children.csv")`: every row gets the same unit, limit and PHI checks as code |
| Agents that look things up (v0.6) | `consult(..., tools: [formulary, max_daily])`: Claude can call your deterministic actions; tools can never receive patient records |
| FHIR hospital records (v0.7) | `load_fhir(Child, from: "ward.json")` reads Patients and their latest Observations (LOINC codes, UCUM units such as lb and °F converted); `export_fhir(to: "doses.json")` saves given doses as MedicationAdministration (`examples/fever/ward_fhir.pulse`) |
| Insurance claims audit (v0.7) | Claims load from FHIR with money units (`GHS`, `USD`, ... never mix); an agent reviews each claim with a tariff tool, and rules block paying for medicine never recorded as given (`examples/claims/`) |
| Medical language (v0.8) | `redact(note)` removes names, phones, dates and IDs from free text; `extract(note, as: Vitals)` reads "T 38.9C, HR 140, SpO2 91%" into unit-checked fields; `mentions(note, "fever")` knows "no fever" means absent |
| AI reads notes into records (v0.8) | `consult("Read: {note}", expect: Findings)` returns a whole checked object, and constraints can compare it with Pulse's own reading |
| Beyond medication (v0.8) | `examples/clinic/`: ETAT triage from nurses' notes, lab results from FHIR with critical-value rules, and a diagnosis team where Records, Paediatrics, Infectious Diseases and Laboratory agents work together |
| Saved records (v0.9) | `records("ward.db")`, `save(child)`, `find(Child)`: versions kept, doses and audit log saved across runs; one run is one transaction |
| Roles and consent (v0.9) | `signoff by "Nurse", "Doctor"` in an agent; staff sign in to `pulse app --staff staff.csv`; patients without AI consent are never sent to the model |
| Mini EHR (v0.9) | `examples/ehr/ward.pulse`: admit children, add nurses' notes, fever medicine with schedules across days, and charts, as a phone app with sign-in |
| Java / PHP style (v1.0) | `int x = 5;`, `function f(Child $c): mg { }`, `String name;` fields, `&&` `\|\|` `!`, `for (int i = 0; i < n; i++)`, `foreach ($xs as $x)`, `x++`, `x += 1`, `c ? a : b`, `new`, `this`, `null`, `echo`, `elseif`, optional `;`. Old style still works, and both can be mixed (`examples/java_style/fever_ward.pulse`) |
| try / catch / throw (v1.0) | Handle data and model errors; safety stops can never be caught |
| Everyday tools (v1.1) | Text (`trim`, `split`, `replace`, `substring`, ...), list (`sort`, `insert`, `slice`, `join`, ...) and map tools; `sum`, `range`, `sqrt`, `pow`, `number()`; files with `read_text`/`write_text`; JSON with `to_json`, `from_json(text, as: List<Child>)`, `read_json`, `write_json`, unit- and limit-checked (`examples/tools/handover.pulse`) |
| Works with PHP and Java (v1.2) | `api function chart(String id): Child for "Doctor" { }`; `pulse serve` answers JSON over HTTP, `pulse call` runs one call from a script; inputs unit- and limit-checked, names only to signed-in staff (`examples/api/`, with `client.php` and `Client.java`) |
| Language topics, medical style (v1.3) | `const`, `enum Triage { ... }`, `switch` that must cover every triage level, `Date` with ages in days, months and years, `ICD10`/`LOINC`/`SNOMED` code types with check digits, and `test "..." { assert ...; }` blocks run by `pulse test` (`examples/topics/`, guide in `docs/TOPICS.md`) |
| Hospital departments (v1.4) | `department Paediatrics { staff "Doctor"; agents SepsisAgent; }`; `refer`, `inbox`, `accept`, `complete`, `handover`, `responsible`: patients move between departments with role checks, saved and audited; agents ask other departments' agents (`examples/hospital/hospital.pulse`) |
| Events and alerts (v1.5) | `on reading(Reading r, List<Reading> before) when r.spo2 < 92 percent { alert(...) }`, `emit reading(r)`; keyed alerts don't repeat until cleared (alarm fatigue), no names in alerts (`examples/monitor/picu_monitor.pulse`) |
| EHR records (v1.6) | `import ehr;` gives Patient, Encounter, VitalSigns, Problem (ICD-10), Allergy (with drug families), MedicationOrder, LabResult (LOINC) and more; `records("clinic.db", encrypted: true)` encrypts every record with `PULSE_DB_KEY` and detects tampering; `versions_of(record)` (`examples/ehr/clinic_ehr.pulse`) |
| Language topics II (v1.7) | protocols (`interface`/`implements` also work), `private`/`protected`, default parameters, recursion, lambdas (`ward.filter(c -> c.temperature >= 38 degC)`), `Set` and triage `Queue`, patterns (`matches`, `find_all`, `replace_all`), `format(x, decimals:)`, `"Temp: " + t` joining, audited `random_int`/`shuffle` (never in agents), `log()`, `http_get`/`http_post`, HL7 v2 (`hl7_field(msg, "OBX-5")`), doc comments and `pulse doc` safety summaries (`examples/v17/sepsis_unit.pulse`) |
| PostgreSQL (v1.8) | `records("postgres://pulse@host/clinic", encrypted: true)` for several computers sharing one database: password only from `PULSE_DB_PASSWORD` (`SecretInCode` otherwise), TLS required to other computers, names encrypted before they leave Pulse, safe with many writers; optional `pip install pg8000` (`docs/POSTGRES.md`, `examples/postgres/shared_clinic.pulse`) |
| Argon IDE and libraries (v1.9) | `argon` opens the Pulse IDE in your browser: project files, editor with Pulse colours, errors underlined as you type, a live simulator (output, variables with confidential values hidden, alerts, doses, files, audit; nothing real is written or sent), terminal, problems, outline, safety doc, phone layout. `pulse install fluids` / `import fluids;` with checksum-verified, compiler-checked libraries: `fluids`, `gcs`, `bmi` (`docs/ARGON.md`, `docs/LIBRARIES.md`) |
| Foundation libraries (v1.11) | `pulse install renal vitals scores dosing labs terminology`: eGFR and CKD/AKI stages, NEWS2 and children's normal ranges, bedside scores (CURB-65, CHA2DS2-VASc, Child-Pugh, MELD...), dose and infusion maths, lab flags and SI conversion, ICD-11/ICD-10/LOINC/SNOMED helpers (`docs/LIBRARIES.md`). Argon drops down fields, actions and library functions when you type a dot (v1.10.1) |
| Clinical care libraries (v1.12) | `growth` (WHO z-scores, MUAC, SAM/MAM), `maternal` (dates, ANC checks, pre-eclampsia, partograph, PPH), `meds` (dose times, dispensing, interactions, reconciliation), `oncology` (TNM, carboplatin, RECIST), `fluids` 1.1 (WHO plans A/B/C, Parkland); libraries reuse each other instead of repeating formulas; working tools in `examples/clinical-tools/` |
| Clinical trial libraries (v1.13) | `trials` (randomisation, visit windows, eligibility), `ecrf` (OpenClinica-style forms, queries, CDISC ODM), `safety` (CTCAE, ICH E2A, WHO-UMC, SUSAR deadlines, MedDRA codes), `cdisc` (SDTM DM/AE/VS/LB/CM, ADaM ADSL, Dataset-JSON 1.1), `standardize` (data standardization agents: rules first, then an AI agent inside the safety cage); pipeline in `examples/clinical-trial/` |
| Bioinformatics libraries (v1.14) | `sequence` (DNA/RNA/protein, translation, FASTA), `genomics` (regions, HGVS, coverage, FASTQ), `variants` (VCF, zygosity, Hardy-Weinberg, ACMG), `pharmacogenomics` (CYP2D6, CYP2C19, CYP2B6, TPMT, DPYD with CPIC-style advice); report in `examples/genomics/` |
| Hardening (v1.14.1) | `declassify(result, reason:)` and `pulse audit`; genotypes stay confidential; Pulse's own random generator (same randomisation on every platform); hash-chained eCRF audit trail; signed agent sign-offs; exact Hardy-Weinberg test; full RECIST 1.1; `CLINICAL_DISCLAIMER.md` and `SECURITY.md` |
| Data and exchange libraries (v1.15) | `stats` (intervals, t, chi-square, Fisher, Kaplan-Meier), `epi` (risk and odds ratios, diagnostic accuracy, rates, epidemiological weeks), `hl7` (v2 messages, OBX, ACK), `fhir` (R4 resources and checked Bundles), `omop` (CDM CSV rows), `openehr` (FLAT compositions), `dicom` (header de-identification), `dhis2` (periods and data value sets); each formula lives in one library and the others import it |
| Rust engine (v2.0) | `pulse run --engine rust` runs checked programs on a bytecode virtual machine written in Rust, about 37 times faster on loops and recursion; the same output and errors as the Python engine, which still checks every program first and runs anything the Rust engine can't yet (`docs/ENGINE.md`) |
| Tools (v2.1) | the Rust engine runs by default once built; `pulse fmt` tidies code without changing its meaning; `pulse repl` tries Pulse line by line with every safety check; Argon shows the type, units and patient-data status of the word at the cursor |
| Everything on Rust (v2.2) | agents and the safety cage, the audit log, events, departments and text tools run on the Rust engine; the AI model, forms, records and web requests are reached through a small bridge to Python; all 188 sample programs give the same output on both engines (`docs/ENGINE.md`) |
| App screen (v0.6) | `form(Child)` and `confirm(p, role: "Nurse")`, run in the terminal or as a phone web page with `pulse app file.pulse` (`examples/fever/fever_app.pulse`) |
| Friendly errors | "did you mean" hints for names, fields, units and types; `pulse explain <ErrorKind>` |

## Language at a glance

```pulse
type SystolicBP = mmHg

class Patient {
    confidential name: Text
    weight: kg limit 0.3 kg .. 400 kg
    egfr: mL/min
}

agent DosingAgent {
    action propose(p: Deidentified<Patient>) -> mg {
        return p.weight * 15 mg/kg because "15 mg/kg loading dose"
    }
    constraint ceiling(dose: mg) {
        require dose <= 2 g else "exceeds 2 g single-dose ceiling"
    }
}

let pt = Patient(name: "Ama", weight: 71 kg, egfr: 22 mL/min)
let proposal = DosingAgent().propose(pt.deidentify())
signoff(proposal, by: "Dr. Owusu")
administer(proposal)
```

The same agent in Java / PHP style (both styles can be mixed):

```pulse
agent DosingAgent {
    function propose(Deidentified<Patient> p): mg {
        return p.weight * 15 mg/kg because "15 mg/kg loading dose";
    }
    constraint ceiling(mg dose) {
        require dose <= 2 g else "exceeds 2 g single-dose ceiling";
    }
}
```

Statements: `let x[: T] = e` (or `Type x = e;`), assignment, `x += e`, `x++`, `try/catch/throw`, `if/else`, `for x in list`, `return e [because "trace"]`,
`require cond else "msg"`. Types: unit expressions, `Number`, `Text`, `Bool`, class names,
`List<T>`, `Proposal<T>`, `Deidentified<C>`, nominal types. Built-ins: `print`, `text`,
`pseudonymize`, `round`, `floor`, `ceil`, `sum`, `range`, `sqrt`, `pow`, `number`, `read_text`, `write_text`, `to_json`, `from_json`, `read_json`, `write_json`, `min`, `max`, `abs`, `signoff`, `administer`, `audit_log`,
`verify_audit`, and `.to(unit)`, `.length`, `.contains()`, `.append()`, `.upper()`.

## Not built (aspirational in the blueprint)

These need far more than a prototype and are not implemented: the Cranelift and
Zig/LLVM native backends (this is an interpreter, so no C-level speed), region-based
memory, PulseHub signed packages (`import` is accepted and ignored), zero-knowledge
proofs, SGX/TrustZone enclaves, k-anonymity and differential privacy, capability
tokens (`ClinicianToken`), GPU offload and molecular types, the anatomy library,
`VitalStream` forecasting, FHIR/DICOM export,
`@realtime` timing proofs, and the Pulse Studio IDE/LSP.

## Known limits of the checker

* The full language definition is in [docs/SPEC.md](docs/SPEC.md).
* Taint is tracked per variable, not per list element or per path; it is conservative
  (it may reject a safe program) rather than permissive.
* Implicit flows are caught for output sinks and variable assignments inside
  PHI-dependent branches, not for every possible side channel (e.g. timing).
* `.length` of a list of patient objects is treated as non-PHI, even if items were added inside a
  PHI-dependent branch.
* Affine units (°C to °F) are not supported; `degC` is its own dimension.
* Runtime redaction of `confidential` fields in `print` exists as a second line of defence only.

## Layout

```
pulse/lexer.py        tokens
pulse/parser.py       recursive-descent parser -> pulse/ast.py
pulse/units.py        unit table, dimensional algebra, Quantity
pulse/types.py        static types
pulse/checker.py      verification engine (units, PHI taint, safety cage, types)
pulse/interpreter.py  runtime (conversion, limits, constraints, sign-off, audit chain)
pulse/model.py        AI model providers for consult() (Anthropic SDK, offline mock)
examples/             passing programs, lib/ (imported), errors/ (rejected), runtime/ (safety stops)
docs/SPEC.md          language specification
tests/test_pulse.py   unit + end-to-end tests
```

## Licence

Pulse is open source under the [Apache License 2.0](LICENSE). It is a software engineering tool, not a medical device: read [CLINICAL_DISCLAIMER.md](CLINICAL_DISCLAIMER.md) before using it near patient care.
