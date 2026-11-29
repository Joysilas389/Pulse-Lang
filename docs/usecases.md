# Use cases: medical software written only in Pulse

Each use case is a complete program in one folder of
[`examples/usecases/`](../examples/usecases/). Every one of them:

- states its safety **requirements** and **hazards** at the top, and `pulse trace` proves each
  requirement has code that satisfies it and a passing test that verifies it;
- has tests that pass with `pulse test`;
- gives the same output on the Python interpreter and the Rust engine (GitHub checks this on
  every push).

They are teaching examples. The clinical thresholds follow common guidance but have not been
validated for clinical use.

| Use case | What it shows |
| :--- | :--- |
| [Paediatric emergency department](../examples/usecases/paediatric_ed/paediatric_ed.pulse) | WHO ETAT triage, age-banded heart and breathing limits proven gap-free with `match`, a sepsis screen, weight-based bolus and ceftriaxone with contracts, and a sepsis bundle as a state machine with a 1-hour antibiotic deadline |
| [Medication safety](../examples/usecases/medication_safety/medication_safety.pulse) | allergy and drug-class blocks, warfarin and serotonergic interactions, Cockcroft-Gault kidney function setting the gentamicin interval, paracetamol daily limits, an AI dose suggestion fenced in by constraints and a nurse's sign-off, and a tamper-evident audit log |
| [Laboratory results interface](../examples/usecases/lab_interface/lab_interface.pulse) | HL7 v2 ORU^R01 messages from a laboratory: message checks and ACK replies, filing only against the right patient, values used only in the expected unit (a glucose in mg/dL is held, not guessed), critical limits, and a phone, read-back and acknowledge call-back escalated after 30 minutes |

## Running them

```sh
pulse run   examples/usecases/paediatric_ed/paediatric_ed.pulse
pulse test  examples/usecases/paediatric_ed/paediatric_ed.pulse
pulse trace examples/usecases/paediatric_ed/paediatric_ed.pulse

pulse run --mock examples/usecases/medication_safety/answers.json examples/usecases/medication_safety/medication_safety.pulse
pulse test  examples/usecases/medication_safety/medication_safety.pulse
pulse trace examples/usecases/medication_safety/medication_safety.pulse

pulse run   examples/usecases/lab_interface/lab_interface.pulse
pulse test  examples/usecases/lab_interface/lab_interface.pulse
pulse trace examples/usecases/lab_interface/lab_interface.pulse
```

`pulse trace FILE --md trace.md` writes the traceability matrix as a Markdown report, ready
for a design history file. `pulse audit FILE` lists every confidential field and every
place confidential data is released with `declassify`.

The medication safety example asks an AI for a dose. `--mock answers.json` gives it
recorded answers, so it runs without an API key; with `ANTHROPIC_API_KEY` set in your
terminal it asks the real model.

## What to read alongside

- [Requirements, hazards and traceability](guide/31-requirements.md)
- [Proven tables with `match`](guide/25-match.md), [contracts](guide/26-contracts.md) and
  [state machines](guide/27-state-machines.md)
- [Privacy](guide/11-privacy.md) and [agents and AI](guide/15-agents-and-ai.md)
- [HL7 v2 messages](api/files.md#hl7_field)
