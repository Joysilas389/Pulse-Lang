# variants

VCF variants, genotypes, population genetics and ACMG classification. Imports `genomics`.

```pulse
import variants;
var v = parse_vcf_line("chr11\t5227002\trs334\tT\tA\t99\tPASS\tGENE=HBB\tGT\t0/1");
echo v.id;                                     // rs334
echo variant_type(v.ref, v.alt);               // SNV
echo zygosity(v.genotype);                     // heterozygous
echo is_transition("A", "G");                  // true
echo frameshift("ACT", "A");                   // true
echo round(hwe_chi_square(380, 440, 180), 2);  // 6.94
echo round(carrier_frequency(400), 3);         // 0.095
echo acmg_classify(["PVS1", "PM2", "PP3"]);    // Pathogenic
```

## What it offers

- `Variant`; `parse_vcf(text)` (multi-allelic lines are split), `parse_vcf_line`, `parse_info`
- `passing`, `variants_in(variants, region)`
- `variant_type`, `is_transition`, `ti_tv`, `frameshift`
- `zygosity`, `phased`, `alt_allele_count`, `allele_frequency`, `info_af`
- `hwe_chi_square`, `in_hwe`, `carrier_frequency(one_in)`
- `acmg_classify(criteria)` (Richards et al. 2015 combining rules), `ba1(population_af)`

The ACMG result combines evidence codes you give it; it does not look up evidence.
