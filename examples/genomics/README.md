# Genomics report

A small tool built on the bioinformatics libraries. It:

1. reads `hbb.fasta` (normal and sickle beta-globin), translates both and finds the base that differs (`sequence`);
2. reads `patient.vcf`, keeps the calls that passed the filters, describes the HBB variant and its zygosity, and combines ACMG evidence codes (`variants`, `genomics`);
3. turns a CYP2B6 and CYP2D6 panel into advice for efavirenz and codeine in an HIV clinic (`pharmacogenomics`).

The patient's name and genotypes are confidential, and so is every result worked out from
them. The report releases the zygosity and the prescribing advice with
`declassify(..., reason: "...")`, and `pulse audit genomics_report.pulse` lists each release
with its reason, the confidential fields and a SHA-256 of every library used.

```
cd examples/genomics
pulse install
pulse run genomics_report.pulse
```

```output
normal protein starts MVHLTPEE, sickle starts MVHLTPVE
bases that differ: 1; GC 60.2 percent
GAG codon at base 19
GAG codon at base 22
GAG codon at base 79
2 calls, 1 passed the filters
HBB NM_000518.5:c.20A>T (substitution, SNV): heterozygous
    one HbS allele: sickle cell trait (HbAS); offer counselling and partner testing
ACMG for rs334 with PS3, PM5, PP3, PP4: Likely pathogenic
ACTION efavirenz: high levels and side effects likely: consider starting at 400 or 200 mg a day
codeine: use the label dose
```

Teaching example only: not validated for clinical use.
