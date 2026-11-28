# terminology

Helpers for ICD-11, ICD-10, LOINC and SNOMED CT codes.

```pulse
import terminology;
echo icd11_chapter_title(icd11_chapter("CA40.0"));  // Diseases of the respiratory system
echo icd11_stem("CA40.0&XN6P4");                    // CA40.0
echo icd10_to_icd11("B50.9");                       // 1F40
echo loinc_valid("2345-7");                         // true
echo loinc_for("haemoglobin");                      // 718-7
echo snomed_valid(snomed_for("malaria"));           // true
echo code_system_of("38341003");                    // SNOMED
```

## What it offers

- `icd11_chapter(code)`, `icd11_chapter_title(n)`, `icd11_stem`, `icd11_category`, `icd11_extensions`
- `icd10_chapter(code)`, `icd10_chapter_title(n)`, `icd10_to_icd11(code)`: starter map of common codes
- `loinc_check_digit`, `loinc_valid(code)`, `loinc_for(name)`: such as "glucose" or "heart_rate"
- `snomed_valid(id)` (Verhoeff check digit), `snomed_kind(id)`, `snomed_for(name)`
- `code_system_of(code)`: guesses ICD11, ICD10, LOINC or SNOMED from the shape

The tables hold common codes only. For production, load the official releases: WHO's ICD-10/ICD-11 mapping tables, the LOINC table, and a licensed SNOMED CT release.

Check results against your local guidelines before clinical use.
