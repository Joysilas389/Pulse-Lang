# genomics

Genome builds, regions, HGVS, coverage and FASTQ reads. Imports `sequence`.

```pulse
import genomics;
var r = parse_region("chr7:117,559,590-117,668,665");
echo r.length();                                                 // 109076
echo normalize_chrom("7");                                       // chr7
echo overlaps(r, parse_region("chr7:117,600,000-117,700,000"));  // true
var h = parse_hgvs("NM_000518.5:c.20A>T");
echo h.variant_type;                                             // substitution
echo hgvs_protein_short("p.Glu7Val");                            // p.E7V
echo phred_scores("II5+");                                       // [40, 40, 20, 10]
echo error_probability(30);                                      // 0.001
echo breadth_of_coverage([0, 12, 35, 40, 8, 31], 20);            // 50 percent
```

## What it offers

- `Region`, `Gene`, `Hgvs`, `FastqRecord`
- `genome_build`, `normalize_chrom`, `chrom_order`, `parse_region`, `overlaps`, `contains_position`, `genes_in`
- `parse_hgvs`, `one_letter`, `hgvs_protein_short`
- `mean_depth`, `breadth_of_coverage`, `low_coverage`
- `parse_fastq`, `phred_scores`, `error_probability`, `mean_quality`, `trim_3prime`, `passing_reads`

VCF files and variant classification are in `variants`, which imports this library.
