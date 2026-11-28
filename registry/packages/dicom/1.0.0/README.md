# dicom

Read DICOM headers from a `dcmdump` text dump and de-identify them by the DICOM Basic Confidentiality Profile. Pixel data is never loaded.

```pulse
import dicom;
Text dump = "(0008,0060) CS [US]                    #   2, 1 Modality\n" +
            "(0010,0010) PN [Owusu^Ama]             #  10, 1 PatientName\n" +
            "(0010,0020) LO [KBTH-001234]           #  12, 1 PatientID\n" +
            "(0009,1001) LO [vendor note]           #  12, 1 PrivateCreator\n" +
            "(0028,0010) US 480                     #   2, 1 Rows\n";
var h = parse_dump(dump);
echo h.length;                                      // 5
echo value_of(h, "(0028,0010)");                    // 480
var clean = deidentify_header(h, "STUDY-0001");
echo value_of(clean.elements, "(0010,0010)");       // STUDY-0001
echo value_of(clean.elements, "(0012,0062)");       // YES
echo clean.removed;                                 // [(0010,0010) PatientName, (0010,0020) PatientID, (0009,1001) private]
echo clean.warnings;                                // [modality US often has text burned into the pixels and BurnedInAnnotation is missing: check the image]
echo dicom_uid_valid("1.2.840.10008.5.1.4.1.1.2");  // true
```

## What it offers

- `DicomElement` (`tag`, `vr`, `value`, `name`), `PHI_TAGS`
- `tag_valid`, `is_private_group` (odd groups), `dicom_uid_valid` (64 characters, no leading zeros)
- `parse_dump(text)`, `value_of(elements, tag)`
- `deidentify_header(elements, pseudonym)`: removes or replaces PHI tags, removes private groups, sets Patient Identity Removed (0012,0062) and the method (0012,0063), and warns about burned-in annotation and ultrasound or secondary capture images that may show names in the pixels
- `to_dump(elements)`

Header de-identification does not clean the image itself. Check flagged images by eye or with a pixel tool before release.
