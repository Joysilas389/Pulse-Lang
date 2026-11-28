# hl7

Read and build HL7 version 2 messages. Separators are always read from the message's own MSH segment, never assumed. Patient identifiers read from PID stay confidential.

```pulse
import hl7;
Text msg = "MSH|^~\\&|LAB|KBTH|EHR|KBTH|20261128083000||ORU^R01|MSG0001|P|2.5\r" +
           "OBX|1|NM|718-7^Hemoglobin^LN||7.9|g/dL|11.0-14.0|L|||F\r" +
           "OBX|2|NM|6690-2^Leukocytes^LN||14.2|10*9/L|4.0-11.0|H|||F";
echo message_type(msg);                                                            // ORU^R01
echo control_id(msg);                                                              // MSG0001
echo message_problems(msg);                                                        // []
var obs = observations(msg);
echo obs[0].describe();                                                            // Hemoglobin (718-7): 7.9 g/dL [L]
echo obs[1].describe();                                                            // Leukocytes (6690-2): 14.2 10*9/L [H]
echo obx_numeric(3, "8310-5", "Body temperature", 38.4, "Cel", "36.0-37.5", "H");  // OBX|3|NM|8310-5^Body temperature^LN||38.4|Cel|36.0-37.5|H|||F
echo ack(msg, "AA", "received", "20261128083005").replace("\r", " / ");            // MSH|^~\&|EHR|KBTH|LAB|KBTH|20261128083005||ACK^R01|MSG0001-ACK|P|2.5 / MSA|AA|MSG0001|received
```

## What it offers

- `separators(msg)`, `message_type`, `control_id`, `hl7_version`, `message_problems` (missing MSH-9, MSH-10, MSH-12)
- `segment_count(msg, name)`, `nth_field(msg, name, index, position)`, `repetitions(msg, name, field)` (whole `~` repetitions)
- `observations(msg)`: every OBX as an `Hl7Observation` (`code`, `name`, `value`, `unit`, `reference_range`, `flag`, `describe()`), with escapes such as `\T\` decoded
- `escape_text(text, separators)`, `obx_numeric(...)`, `ack(msg, code, note, timestamp)` (AA, AE or AR)

FHIR is in `fhir`. Use `observations` for lab results; identifiers in PID are PHI and need `declassify` with a reason before they can leave the program.
