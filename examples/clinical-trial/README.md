# A clinical trial, from site data to CDISC

`trial_pipeline.pulse` runs a small malaria trial end to end with the trial libraries:

1. **trials**: randomise subjects (reproducible block list) and plan visit windows.
2. **ecrf**: capture vital signs on an OpenClinica-style form; edit checks raise a query, the site answers it, the form is completed.
3. **standardize**: map the site's own test names to CDISC terms. Rules map what they can; the `StandardizationAgent` proposes the rest, its answer is blocked unless it is in the CDISC codelist, and a data manager signs it off.
4. **safety**: record an adverse event and check whether it is a SUSAR.
5. **cdisc**: build SDTM DM, VS and AE, check conformance, and write Dataset-JSON 1.1 files and CDISC ODM XML to `out/`.

```sh
pulse install
pulse run --mock answers.json trial_pipeline.pulse
```

`--mock answers.json` supplies the agent's answers so the example runs offline. Without it the
agent asks Claude (set `ANTHROPIC_API_KEY` in your terminal first).

Teaching example only: not validated for regulatory use.
