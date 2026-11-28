# variants

VCF variants, genotypes, population genetics and ACMG classification. Imports `genomics`.

```pulse
import variants;
var v = parse_vcf_line("chr11\t5227002\trs334\tT\tA\t99\tPASS\tGENE=HBB\tGT\t0/1");
echo v.id;                                                               // rs334
echo variant_type(v.ref, v.alt);                                         // SNV
echo declassify(zygosity(v.genotype), reason: "result for the report");  // heterozygous
echo is_transition("A", "G");                                            // true
echo frameshift("ACT", "A");                                             // true
echo round(hwe_chi_square(380, 440, 180), 2);                            // 6.94
echo round(carrier_frequency(400), 3);                                   // 0.095
echo acmg_classify(["PVS1", "PM2", "PP3"]);                              // Pathogenic
```

## What it offers

- `Variant`; `parse_vcf(text)` (multi-allelic lines are split), `parse_vcf_line`, `parse_info`
- `passing`, `variants_in(variants, region)`
- `variant_type` (SNV, MNV, insertion, deletion, complex, spanning deletion `*`, symbolic `<DEL>`), `is_transition`, `ti_tv`, `frameshift`
- `zygosity`, `phased`, `split_genotype` (multi-allelic sites, as bcftools norm -m-), `alt_allele_count`, `allele_frequency`, `info_af`
- `hwe_exact_p` (Wigginton 2005 exact test), `hwe_chi_square`, `in_hwe` (exact test), `carrier_frequency(one_in)`
- `acmg_classify(criteria)` (Richards et al. 2015 combining rules), `ba1(population_af)`

`Variant.genotype` is confidential: release a result with `declassify(..., reason:)`.
The ACMG result combines evidence codes you give it; it does not look up evidence.
