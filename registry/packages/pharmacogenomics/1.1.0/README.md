# pharmacogenomics

Star-allele genotypes to phenotypes and CPIC-style prescribing advice.

```pulse
import pharmacogenomics;
echo cyp2d6("*1/*17").describe();                        // CYP2D6 *1/*17: normal metabolizer (activity score 1.5)
echo cyp2b6("*6/*6").describe();                         // CYP2B6 *6/*6: poor metabolizer
echo cyp2c19("*1/*2").describe();                        // CYP2C19 *1/*2: intermediate metabolizer
echo dpyd("c.1905+1G>A", "normal").describe();           // DPYD c.1905+1G>A / normal: intermediate metabolizer (activity score 1)
echo advice_for("efavirenz", [cyp2b6("*6/*6")]).advice;  // high levels and side effects likely: consider starting at 400 or 200 mg a day
echo codeine_advice(cyp2d6("*4/*4")).advice;             // avoid codeine: little pain relief; use a non-opioid or an opioid not metabolised by CYP2D6
```

## What it offers

- `PgxResult`, `PgxAdvice`
- `alleles`, `copies`, `base_allele`, `cyp2d6_allele_activity`, `dpyd_variant_activity`
- `cyp2d6`, `cyp2c19`, `cyp2b6`, `tpmt`, `dpyd(first, second)`
- `codeine_advice`, `clopidogrel_advice`, `efavirenz_advice`, `thiopurine_advice`, `fluoropyrimidine_advice`
- `advice_for(drug, results)` picks the right gene result for a drug

Includes alleles common in African populations (CYP2D6*17 and *29, CYP2B6*6 and *18). The advice is a summary: always check the current CPIC guideline and the drug label. Teaching use only.

## New in 1.1.0

- an unknown or uncalled allele (`*1/*99`, `./.`, `*1/?`) gives phenotype `"indeterminate"` with a `flag`, never `*1`; the advice says to confirm the genotype
- `well_formed(diplotype)`, `indeterminate(gene, diplotype, why)`
- CYP2D6 copy number: `*5` (deletion), `*2x2`, `*1xN`
- results worked out from a confidential diplotype are confidential; release advice with `declassify(advice, reason: "...")`
