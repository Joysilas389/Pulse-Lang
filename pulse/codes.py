"""Clinical codes as types (v1.3): ICD10, LOINC and SNOMED.

A code is checked when it is made: ICD10("J18.9"), LOINC("8310-5"), SNOMED("38341003").
LOINC codes carry a mod-10 check digit and SNOMED CT identifiers a Verhoeff check digit, so
a mistyped code is caught instead of silently pointing at the wrong test or diagnosis.

The names below are a small built-in table for describe(), not the full code systems.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SYSTEMS = ("ICD10", "LOINC", "SNOMED")

ICD10_NAMES = {
    "A09": "Infectious gastroenteritis and colitis, unspecified",
    "A41.9": "Sepsis, unspecified organism",
    "B50.9": "Plasmodium falciparum malaria, unspecified",
    "B54": "Unspecified malaria",
    "D64.9": "Anaemia, unspecified",
    "E11.9": "Type 2 diabetes mellitus without complications",
    "E86": "Volume depletion (dehydration)",
    "I10": "Essential (primary) hypertension",
    "J06.9": "Acute upper respiratory infection, unspecified",
    "J18.9": "Pneumonia, unspecified organism",
    "J45.9": "Asthma, unspecified",
    "N39.0": "Urinary tract infection, site not specified",
    "R50.9": "Fever, unspecified",
}

LOINC_NAMES = {
    "8310-5": "Body temperature",
    "8867-4": "Heart rate",
    "9279-1": "Respiratory rate",
    "59408-5": "Oxygen saturation in arterial blood by pulse oximetry",
    "29463-7": "Body weight",
    "8302-2": "Body height",
    "8480-6": "Systolic blood pressure",
    "8462-4": "Diastolic blood pressure",
    "718-7": "Hemoglobin [Mass/volume] in Blood",
    "2345-7": "Glucose [Mass/volume] in Serum or Plasma",
    "2160-0": "Creatinine [Mass/volume] in Serum or Plasma",
    "2823-3": "Potassium [Moles/volume] in Serum or Plasma",
    "2951-2": "Sodium [Moles/volume] in Serum or Plasma",
}

SNOMED_NAMES = {
    "22298006": "Myocardial infarction",
    "38341003": "Hypertensive disorder",
    "73211009": "Diabetes mellitus",
    "386661006": "Fever",
    "233604007": "Pneumonia",
}

NAMES = {"ICD10": ICD10_NAMES, "LOINC": LOINC_NAMES, "SNOMED": SNOMED_NAMES}


@dataclass(frozen=True)
class Code:
    system: str
    code: str

    def __str__(self) -> str:
        return self.code


def luhn_digit(digits: str) -> int:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


_V_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
        [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
        [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_V_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
        [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _V_D[c][_V_P[i % 8][int(ch)]]
    return c == 0


def problem(system: str, text: str) -> str | None:
    """Why text is not a valid code of this system, or None if it is."""
    if system == "ICD10":
        if not re.fullmatch(r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?", text):
            return f"'{text}' is not an ICD-10 code (a letter, two characters, then an optional '.' part, e.g. J18.9)"
        return None
    if system == "LOINC":
        m = re.fullmatch(r"(\d{1,7})-(\d)", text)
        if not m:
            return f"'{text}' is not a LOINC code (digits, '-', check digit, e.g. 8310-5)"
        if luhn_digit(m.group(1)) != int(m.group(2)):
            return f"LOINC {text} has the wrong check digit (expected {m.group(1)}-{luhn_digit(m.group(1))}): mistyped?"
        return None
    if system == "SNOMED":
        if not re.fullmatch(r"\d{6,18}", text):
            return f"'{text}' is not a SNOMED CT identifier (6 to 18 digits, e.g. 38341003)"
        if not verhoeff_ok(text):
            return f"SNOMED CT {text} fails its check digit: mistyped?"
        return None
    return f"unknown code system {system}"


def make(system: str, text: str) -> Code:
    text = text.strip().upper() if system == "ICD10" else text.strip()
    why = problem(system, text)
    if why:
        raise ValueError(why)
    return Code(system, text)


def describe(code: Code) -> str:
    return NAMES.get(code.system, {}).get(code.code, "")
