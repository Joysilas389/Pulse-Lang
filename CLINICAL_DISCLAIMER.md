# Clinical disclaimer

Pulse is a programming language and a set of software libraries. It is a tool for building
clinical software, not a medical device and not a source of medical advice.

- **No clinical validation.** The formulas, thresholds, tables and advice in Pulse's libraries
  (dosing, growth, maternal, oncology, pharmacogenomics, safety, CDISC and the others) follow
  the published sources named in their comments, but they have not been validated for use with
  real patients. Starter tables (such as the medicine interaction table) are deliberately
  incomplete.
- **Local validation is required.** Before any program written in Pulse is used in patient
  care, the organisation using it must check every calculation against its own protocols and
  current guidelines, test it with its own data, and have it reviewed by qualified clinicians.
- **Regulatory clearance is the user's responsibility.** Software that informs diagnosis or
  treatment may be a medical device (for example under the EU MDR, the US FDA's rules for
  software as a medical device, or Ghana FDA requirements). Getting the required clearance,
  quality management (such as ISO 13485 and IEC 62304) and clinical risk management
  (ISO 14971) is the responsibility of whoever deploys it.
- **AI agents advise; people decide.** Pulse keeps AI agents inside a safety cage and requires
  sign-off, but a qualified person remains responsible for every clinical decision.
- **Guidelines change.** CPIC, WHO, CTCAE, CDISC and other standards are revised. Check the
  current version before relying on any rule here.

Pulse is provided "as is", without warranty of any kind, under the Apache License 2.0 (see
LICENSE).
