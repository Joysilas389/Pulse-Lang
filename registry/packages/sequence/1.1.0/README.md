# sequence

DNA, RNA and protein sequences.

```pulse
import sequence;
echo reverse_complement("ATGGTGCAC");                 // GTGCACCAT
echo transcribe("ATGGTG");                            // AUGGUG
echo gc_content("ATGGTGCACCTG");                      // 58.3333 percent
echo translate("ATGGTGCACCTGACTCCTGAGGAG", 0, true);  // MVHLTPEE
echo three_letter("MVH");                             // Met-Val-His
echo melting_temperature("ATGGTGCACCTGACTCC");        // 49.4647 degC
echo hamming_distance("GAGGAG", "GTGGAG");            // 1
echo find_motif("GAGGAGAAG", "GAG");                  // [1, 4]
```

## What it offers

- `FastaRecord`; `parse_fasta(text)`, `to_fasta(record, width)`
- `clean_sequence`, `is_dna`, `is_rna`, `is_protein`
- `reverse`, `complement`, `reverse_complement`, `transcribe`, `back_transcribe`
- `base_counts`, `gc_content`, `melting_temperature`
- `codon_to_amino_acid`, `translate(seq, frame, to_stop)` (frame 0, 1 or 2), `three_letter`, `find_orfs`
- `find_motif` (1-based positions), `hamming_distance`, `kmers`, `kmer_counts`
- constants `CODONS` (standard genetic code) and `THREE_LETTER`

Chromosomes, regions, HGVS and reads are in `genomics`, which imports this library.

## New in 1.1.0

- `IUPAC` codes (N, R, Y, S, W, K, M, B, D, H, V) in `is_dna`, `is_rna` and `complement`; `matches_iupac(base, code)`
- soft-masked (lower-case) bases keep their case in `complement`; `masked_regions(seq)`
- privacy: a person's sequence is genetic data: keep it confidential, release results with `declassify()`
