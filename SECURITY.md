# Security policy

Pulse handles patient data, so security problems matter. Thank you for reporting them
responsibly.

## Reporting a vulnerability

- Please **do not** open a public issue for a security problem.
- Use GitHub's private vulnerability reporting: on the repository page, open **Security**,
  then **Report a vulnerability**.
- Include what you found, how to reproduce it (a small `.pulse` program is ideal), and what an
  attacker could do with it.

We aim to acknowledge a report within 7 days and to agree a fix and a disclosure date with you.
Please give us a reasonable time (normally up to 90 days) to release a fix before publishing.

## What counts

Especially welcome:

- a program that gets confidential (PHI) data past the checker to an output (screen, file, log,
  network, AI model) without `deidentify()`, `pseudonymize()`, `redact()` or an audited
  `declassify()`;
- a way around an agent's safety cage (constraints, sign-off) or prompt injection that changes
  what an agent does;
- tampering with an audit trail (the interpreter's or the `ecrf` library's) that verification
  does not detect;
- a library install that skips the registry's checksum check;
- secrets (`PULSE_DB_KEY`, `PULSE_DB_PASSWORD`, API keys) ending up in logs, files or output.

## Supported versions

Security fixes go into the latest release on `main`.

## Secrets

Never put API keys, database keys or passwords in Pulse code, examples or issues. Pulse reads
them from environment variables only (`ANTHROPIC_API_KEY`, `PULSE_DB_KEY`, `PULSE_DB_PASSWORD`).
