# openehr

Build openEHR compositions in the FLAT format used by EHRbase and other openEHR servers, with archetype IDs, paths, units and ranges checked first.

```pulse
import openehr;
echo archetype_id_valid("openEHR-EHR-OBSERVATION.blood_pressure.v2");            // true
echo parse_archetype_id("openEHR-EHR-OBSERVATION.body_temperature.v2").concept;  // body_temperature
var c = flat_composition("vital_signs.v1", "en", "GH", "Nurse A. Mensah");
add_blood_pressure(c, "vital_signs/blood_pressure:0/any_event:0", 128, 84);
add_pulse_rate(c, "vital_signs/pulse:0/any_event:0", 96);
add_body_temperature(c, "vital_signs/body_temperature:0/any_event:0", 38.4, "Cel");
echo c.count();                                                                  // 11
echo c.values["vital_signs/blood_pressure:0/any_event:0/systolic|unit"];         // "mm[Hg]"
```

## What it offers

- `ArchetypeId`, `archetype_id_valid`, `parse_archetype_id` (RM entity, concept, version)
- `FlatComposition`, `flat_composition(template, language, territory, composer)`, `check_path`
- Setters: `set_text`, `set_quantity` (unit must be in the allowed list), `set_coded`, `set_datetime`
- Vital signs: `add_blood_pressure` (systolic above diastolic), `add_pulse_rate`, `add_body_temperature` (Cel or [degF])
- `flat_json(c)`: keys sorted so the same composition always gives the same text

The paths must match your template; ask your openEHR server for the web template to get them.
