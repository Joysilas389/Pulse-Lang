"""HL7 version 2 messages: the pipe-and-hat format most hospital systems still exchange.

    MSH|^~\\&|LAB|KBTH|EHR|KBTH|20261128083000||ORU^R01|MSG0001|P|2.5
    PID|1||KBTH-001234^^^KBTH^MR||Owusu^Ama||20220314|F
    OBX|1|NM|8310-5^Body temperature^LN||38.9|Cel|36.1-37.2|H

A field is named SEG-n, optionally with a component (SEG-n.c) and subcomponent (SEG-n.c.s).
Only the first repetition of a repeated field is read.
"""
from __future__ import annotations

import re

SPEC = re.compile(r"([A-Z][A-Z0-9]{2})-([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?")


def segments(msg: str) -> list[str]:
    return [s for s in re.split(r"\r\n|\r|\n", msg.strip()) if s.strip()]


def _separators(msg: str):
    for seg in segments(msg):
        if seg.startswith("MSH") and len(seg) >= 8:
            enc = seg[4:8]
            return seg[3], enc[0], enc[1], enc[2], enc[3] if len(enc) > 3 else "&"
    return "|", "^", "~", "\\", "&"


def _unescape(text: str, fs: str, cs: str, rs: str, esc: str, ss: str) -> str:
    if esc not in text:
        return text
    table = {"F": fs, "S": cs, "R": rs, "E": esc, "T": ss, ".br": "\n"}
    return re.sub(re.escape(esc) + r"(F|S|R|E|T|\.br)" + re.escape(esc), lambda m: table[m.group(1)], text)


def segments_named(msg: str, name: str) -> list[str]:
    return [s for s in segments(msg) if s[:3] == name]


def field(msg: str, spec: str) -> str:
    m = SPEC.fullmatch(spec)
    if not m:
        raise ValueError(f"'{spec}' is not an HL7 field like PID-5.1")
    name, n = m.group(1), int(m.group(2))
    comp = int(m.group(3)) if m.group(3) else None
    sub = int(m.group(4)) if m.group(4) else None
    fs, cs, rs, esc, ss = _separators(msg)
    found = segments_named(msg, name)
    if not found:
        return ""
    parts = found[0].split(fs)
    if name == "MSH":
        # MSH-1 is the field separator itself, so MSH-n sits one place earlier.
        if n == 1:
            return fs
        if n == 2:
            return parts[1] if len(parts) > 1 else ""
        idx = n - 1
    else:
        idx = n
    if idx >= len(parts) or n < 1:
        return ""
    value = parts[idx].split(rs)[0]
    if comp is not None:
        cparts = value.split(cs)
        value = cparts[comp - 1] if 0 < comp <= len(cparts) else ""
        if sub is not None:
            sparts = value.split(ss)
            value = sparts[sub - 1] if 0 < sub <= len(sparts) else ""
    return _unescape(value, fs, cs, rs, esc, ss)
