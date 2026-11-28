"""FHIR (R4) import and export for Pulse.

`load_fhir(Class, from: "bundle.json")` turns a FHIR Bundle into Pulse objects. What each
field is read from comes from its `fhir "..."` annotation, or from a built-in default for
common field names (weight, temperature, heart_rate, ...). Three kinds of record are read:

* Patient, with that patient's latest Observations (fields with a LOINC code);
* Claim, an insurance claim, with its items as a `List<Item>` field (`fhir "Claim.item"`);
* MedicationAdministration, a dose that was given.

`export_fhir(to: "file.json")` writes every dose Pulse administered as a FHIR
MedicationAdministration in a Bundle, so other hospital systems can read it.

Only the standard library is used.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from .units import Quantity, format_units

# Where common field names come from when a field has no `fhir "..."` annotation.
DEFAULT_SOURCES = {
    "name": "Patient.name", "age": "Patient.age", "birth_date": "Patient.birthDate",
    "sex": "Patient.gender", "gender": "Patient.gender", "mrn": "Patient.identifier",
    "weight": "29463-7", "height": "8302-2", "temperature": "8310-5",
    "heart_rate": "8867-4", "pulse": "8867-4", "resp_rate": "9279-1", "respiratory_rate": "9279-1",
    "spo2": "59408-5", "systolic": "8480-6", "systolic_bp": "8480-6", "diastolic": "8462-4",
    "diastolic_bp": "8462-4", "egfr": "62238-1", "creatinine": "2160-0", "potassium": "2823-3",
    "sodium": "2951-2", "glucose": "2345-7", "lactate": "2524-7",
}
# Codes that mean the same measurement.
SAME_AS = {"59408-5": {"59408-5", "2708-6"}, "62238-1": {"62238-1", "33914-3", "98979-8"}}

PATIENT_PATHS = {"Patient.id", "Patient.name", "Patient.age", "Patient.birthDate", "Patient.gender",
                 "Patient.identifier"}
CLAIM_PATHS = {"Claim.id", "Claim.status", "Claim.use", "Claim.created", "Claim.patient", "Claim.provider",
               "Claim.insurer", "Claim.total", "Claim.diagnosis", "Claim.item"}
ITEM_PATHS = {"item.product", "item.quantity", "item.unitPrice", "item.net", "item.servicedDate"}
MEDADMIN_PATHS = {"MedicationAdministration.id", "MedicationAdministration.medication",
                  "MedicationAdministration.dose", "MedicationAdministration.patient",
                  "MedicationAdministration.effective", "MedicationAdministration.performer",
                  "MedicationAdministration.status"}
ALL_PATHS = PATIENT_PATHS | CLAIM_PATHS | ITEM_PATHS | MEDADMIN_PATHS

# UCUM code -> Pulse unit text (codes not listed are tried as Pulse units directly)
UCUM_TO_PULSE = {
    "Cel": "degC", "mm[Hg]": "mmHg", "/min": "bpm", "{beats}/min": "bpm", "{breaths}/min": "bpm",
    "%": "percent", "ug": "mcg", "mL/min/{1.73_m2}": "mL/min", "mL/min/1.73m2": "mL/min",
    "h": "hours", "d": "days", "1": "", "{tbl}": "", "{tablet}": "",
}
PULSE_TO_UCUM = {"degC": "Cel", "mmHg": "mm[Hg]", "bpm": "/min", "percent": "%", "mcg": "ug",
                 "hours": "h", "hour": "h", "days": "d", "day": "d"}


class FhirError(Exception):
    pass


def source_of(fi) -> str | None:
    return fi.decl.fhir or DEFAULT_SOURCES.get(fi.name)


def resource_kind(sources) -> str:
    """Which FHIR resource a class is built from, judged by its fields' sources."""
    kinds = set()
    for src in sources:
        if src is None:
            continue
        if src.startswith("Claim."):
            kinds.add("Claim")
        elif src.startswith("MedicationAdministration."):
            kinds.add("MedicationAdministration")
        elif src.startswith("item."):
            kinds.add("item")
        else:
            kinds.add("Patient")
    if len(kinds) > 1:
        raise FhirError("fields read from different FHIR records: " + ", ".join(sorted(kinds)))
    return kinds.pop() if kinds else "Patient"


def ucum_to_text(value, code: str | None, unit: str | None) -> str:
    """A FHIR valueQuantity as Pulse text, e.g. '38.9 degC' or '35.2 lb' handled below."""
    code = code or unit or ""
    if code == "[lb_av]":
        return f"{float(value) * 0.45359237} kg"
    if code == "[degF]":
        return f"{(float(value) - 32) * 5 / 9} degC"
    if code == "[in_i]":
        return f"{float(value) * 2.54} cm"
    pulse_unit = UCUM_TO_PULSE.get(code, code)
    return f"{value} {pulse_unit}".strip()


def unit_to_ucum(units: dict) -> str:
    text = format_units(units)
    return PULSE_TO_UCUM.get(text, text)


def _date(s: str | None):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromisoformat(s[:10])
        except ValueError:
            return None


def _codes(concept: dict | None) -> set:
    return {c.get("code") for c in (concept or {}).get("coding", []) if c.get("code")}


def _concept_text(concept: dict | None) -> str:
    concept = concept or {}
    if concept.get("text"):
        return concept["text"]
    for c in concept.get("coding", []):
        if c.get("display"):
            return c["display"]
    for c in concept.get("coding", []):
        if c.get("code"):
            return c["code"]
    return ""


def _ref_text(ref: dict | None) -> str:
    ref = ref or {}
    return ref.get("reference") or ref.get("display") or (ref.get("identifier") or {}).get("value", "")


def _money(m: dict | None) -> str | None:
    if not m or "value" not in m:
        return None
    return f"{m['value']} {m.get('currency', '')}".strip()


class Bundle:
    def __init__(self, data: dict, name: str):
        if not isinstance(data, dict):
            raise FhirError(f"{name} is not a FHIR resource")
        if data.get("resourceType") == "Bundle":
            resources = [e.get("resource") for e in data.get("entry", []) if isinstance(e, dict)]
            self.full_urls = {e.get("fullUrl"): e.get("resource") for e in data.get("entry", [])
                              if isinstance(e, dict) and e.get("fullUrl")}
        else:
            resources, self.full_urls = [data], {}
        self.resources = [r for r in resources if isinstance(r, dict)]
        self.name = name
        self.as_of = _date(data.get("timestamp")) or datetime.now(timezone.utc)

    def of_type(self, t: str) -> list:
        return [r for r in self.resources if r.get("resourceType") == t]

    def patient_keys(self, p: dict) -> set:
        keys = {f"Patient/{p.get('id')}"}
        for url, r in self.full_urls.items():
            if r is p:
                keys.add(url)
        return keys

    # ---- Patient + Observations -------------------------------------------------
    def latest_observation(self, keys: set, code: str):
        want = SAME_AS.get(code, {code})
        best, best_time = None, None
        for o in self.of_type("Observation"):
            if _ref_text(o.get("subject")) not in keys or o.get("status") in ("entered-in-error", "cancelled"):
                continue
            t = _date(o.get("effectiveDateTime") or o.get("issued")) or datetime.min.replace(tzinfo=timezone.utc)
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            candidates = []
            if _codes(o.get("code")) & want:
                candidates.append(o)
            for comp in o.get("component", []):         # e.g. a blood pressure panel
                if _codes(comp.get("code")) & want:
                    candidates.append(comp)
            for c in candidates:
                if best_time is None or t > best_time:
                    best, best_time = c, t
        return best

    def patient_value(self, p: dict, path: str) -> str | None:
        if path == "Patient.id":
            return p.get("id")
        if path == "Patient.name":
            names = p.get("name") or []
            if not names:
                return None
            n = names[0]
            return n.get("text") or " ".join(n.get("given", []) + ([n["family"]] if n.get("family") else []))
        if path == "Patient.gender":
            return p.get("gender")
        if path == "Patient.birthDate":
            return p.get("birthDate")
        if path == "Patient.identifier":
            ids = p.get("identifier") or []
            return ids[0].get("value") if ids else None
        if path == "Patient.age":
            born = _date(p.get("birthDate"))
            if born is None:
                return None
            today = self.as_of.date()
            b = born.date()
            years = today.year - b.year - ((today.month, today.day) < (b.month, b.day))
            return str(years)
        raise FhirError(f"unknown Patient source '{path}'")

    def observation_value(self, p: dict, code: str) -> str | None:
        o = self.latest_observation(self.patient_keys(p), code)
        if o is None:
            return None
        if "valueQuantity" in o:
            q = o["valueQuantity"]
            return ucum_to_text(q.get("value"), q.get("code"), q.get("unit"))
        for k in ("valueString", "valueInteger", "valueBoolean"):
            if k in o:
                v = o[k]
                return ("yes" if v else "no") if isinstance(v, bool) else str(v)
        if "valueCodeableConcept" in o:
            return _concept_text(o["valueCodeableConcept"])
        return None

    # ---- Claim --------------------------------------------------------------------
    def claim_value(self, c: dict, path: str):
        if path in ("Claim.id", "Claim.status", "Claim.use", "Claim.created"):
            return c.get(path.split(".")[1])
        if path in ("Claim.patient", "Claim.provider", "Claim.insurer"):
            return _ref_text(c.get(path.split(".")[1]))
        if path == "Claim.total":
            return _money(c.get("total"))
        if path == "Claim.diagnosis":
            return ", ".join(_concept_text(d.get("diagnosisCodeableConcept")) for d in c.get("diagnosis", [])) or None
        if path == "Claim.item":
            return c.get("item", [])
        raise FhirError(f"unknown Claim source '{path}'")

    @staticmethod
    def item_value(it: dict, path: str):
        if path == "item.product":
            return _concept_text(it.get("productOrService"))
        if path == "item.quantity":
            q = it.get("quantity")
            return None if q is None else ucum_to_text(q.get("value"), q.get("code"), q.get("unit"))
        if path == "item.unitPrice":
            return _money(it.get("unitPrice"))
        if path == "item.net":
            return _money(it.get("net"))
        if path == "item.servicedDate":
            return it.get("servicedDate")
        raise FhirError(f"unknown Claim item source '{path}'")

    # ---- MedicationAdministration -------------------------------------------------
    @staticmethod
    def medadmin_value(m: dict, path: str):
        field = path.split(".", 1)[1]
        if field in ("id", "status"):
            return m.get(field)
        if field == "medication":
            return _concept_text(m.get("medicationCodeableConcept")) or _ref_text(m.get("medicationReference"))
        if field == "patient":
            return _ref_text(m.get("subject"))
        if field == "effective":
            return m.get("effectiveDateTime") or (m.get("effectivePeriod") or {}).get("start")
        if field == "performer":
            perf = m.get("performer") or []
            return _ref_text(perf[0].get("actor")) if perf else None
        if field == "dose":
            d = (m.get("dosage") or {}).get("dose")
            return None if d is None else ucum_to_text(d.get("value"), d.get("code"), d.get("unit"))
        raise FhirError(f"unknown MedicationAdministration source '{path}'")


def read_bundle(path: str) -> Bundle:
    import os
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as e:
            raise FhirError(f"{os.path.basename(path)} is not valid JSON: {e.msg} (line {e.lineno})")
    return Bundle(data, os.path.basename(path))


def administrations_bundle(history: list, base_time: datetime) -> dict:
    """Doses Pulse administered, as a FHIR R4 Bundle of MedicationAdministration resources."""
    entries = []
    for i, h in enumerate(history, start=1):
        q: Quantity = h["value"]
        drug = h["source"].split(".")[-1]
        for prefix in ("propose_", "suggest_", "dose_"):
            if drug.startswith(prefix):
                drug = drug[len(prefix):]
        when = base_time + timedelta(seconds=h["time"])
        subject = {"reference": h["ref"]} if h.get("ref") else {"display": h.get("anon", "unidentified patient")}
        res = {
            "resourceType": "MedicationAdministration",
            "id": f"pulse-dose-{i}",
            "status": "completed",
            "medicationCodeableConcept": {"text": drug.replace("_", " ")},
            "subject": subject,
            "effectiveDateTime": when.isoformat(timespec="seconds"),
            "performer": [{"actor": {"display": h.get("by") or "unknown"}}],
            "note": [{"text": f"Proposed by {h['source']}: {h.get('trace') or ''}".strip()}],
            "dosage": {"dose": {"value": round(q.value, 6), "unit": format_units(q.units),
                                "system": "http://unitsofmeasure.org", "code": unit_to_ucum(q.units)}},
        }
        entries.append({"fullUrl": f"urn:pulse:medadmin:{i}", "resource": res})
    return {"resourceType": "Bundle", "type": "collection",
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "entry": entries}


def date_text(d: date | datetime) -> str:
    return d.isoformat()
