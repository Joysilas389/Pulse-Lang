"""Everyday tools (v1.1): JSON in and out, typed by Pulse's own types.

JSON written by Pulse is plain, so PHP, Java or JavaScript can read it:
  quantity with a unit  -> {"value": 240, "unit": "mg"}
  plain Number          -> 240
  object                -> {"field": ...}   (only the fields the value has: a de-identified
                                             object has no confidential fields)
  map                   -> {"key": ...}
  proposal              -> {"value": ..., "status": ..., "trace": ..., ...}

JSON read into a Pulse type accepts, for a quantity: 16 (taken in the declared unit),
"16 kg" or {"value": 16, "unit": "kg"}, converted to the declared unit.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

from .types import AnyT, BoolT, CodeT, DateT, EnumT, InstT, ListT, MapT, NumT, TextT
from .units import Quantity, format_units


def to_plain(v):
    """A Pulse value as JSON-ready Python data."""
    from .interpreter import Instance, Proposal, ModelAnswer, EnumVal
    from .codes import Code
    from datetime import date
    if isinstance(v, (EnumVal, Code)):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Quantity):
        if math.isfinite(v.value) and v.value != 0:
            # 15 significant digits: drops float noise (7.000000000000001 is 7), as the Rust engine does
            v = Quantity(float(f"{v.value:.15g}"), v.units, v.tag)
        if not v.units:
            return int(v.value) if float(v.value).is_integer() and abs(v.value) < 2 ** 53 else v.value
        num = int(v.value) if float(v.value).is_integer() else v.value
        return {"value": num, "unit": format_units(v.units)}
    if isinstance(v, bool) or isinstance(v, str) or v is None:
        return v
    if isinstance(v, list):
        return [to_plain(x) for x in v]
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            key = k
            if isinstance(k, tuple):           # Quantity map keys are stored as (value, units)
                key = k[0]
            if isinstance(key, float):
                key = str(int(key)) if key.is_integer() else str(key)
            out[str(key)] = to_plain(x)
        return out
    if isinstance(v, Instance):
        return {k: to_plain(x) for k, x in v.fields.items()}
    if isinstance(v, Proposal):
        return {"value": to_plain(v.value), "status": v.status, "trace": v.trace,
                "violations": list(v.violations), "conflicts": list(v.conflicts)}
    if isinstance(v, ModelAnswer):
        return {"value": to_plain(v.value), "reason": v.reason}
    return str(v)


def from_plain(interp, data, t, where: str = "value"):
    """JSON data as a value of Pulse type t. Raises ValueError with a readable path."""
    from .interpreter import parse_field_text
    if isinstance(t, AnyT):
        return data
    if isinstance(t, (EnumT, DateT, CodeT)):
        if not isinstance(data, str):
            raise ValueError(f"{where} should be text ({t})")
        try:
            return parse_field_text(data, SimpleNamespace(type=t))
        except ValueError as err:
            raise ValueError(f"{where}: {err}")
    if isinstance(t, BoolT):
        if isinstance(data, bool):
            return data
        raise ValueError(f"{where} should be true or false")
    if isinstance(t, TextT):
        if isinstance(data, str):
            return data
        raise ValueError(f"{where} should be text")
    if isinstance(t, NumT):
        if isinstance(data, bool):
            raise ValueError(f"{where} should be a number")
        if isinstance(data, (int, float)):
            if not math.isfinite(data):
                raise ValueError(f"{where} is not a finite number")
            return Quantity(float(data), dict(t.units), t.tag)
        if isinstance(data, dict) and "value" in data:
            text = f"{data['value']} {data.get('unit', '')}".strip()
        elif isinstance(data, str):
            text = data
        else:
            what = f"a quantity in {format_units(t.units)}" if t.units else "a number"
            raise ValueError(f"{where} should be {what}")
        try:
            return parse_field_text(text, SimpleNamespace(type=t))
        except ValueError as err:
            raise ValueError(f"{where}: {err}")
    if isinstance(t, ListT):
        if not isinstance(data, list):
            raise ValueError(f"{where} should be a list")
        return [from_plain(interp, x, t.elem, f"{where}[{i}]") for i, x in enumerate(data)]
    if isinstance(t, MapT):
        if not isinstance(data, dict):
            raise ValueError(f"{where} should be an object")
        out = {}
        for k, x in data.items():
            key = k
            if isinstance(t.key, NumT):
                try:
                    key = Quantity(float(k), dict(t.key.units))
                except ValueError:
                    raise ValueError(f"{where}: key '{k}' should be a number")
            out[interp.key(key)] = from_plain(interp, x, t.value, f"{where}.{k}")
        return out
    if isinstance(t, InstT):
        if not isinstance(data, dict):
            raise ValueError(f"{where} should be an object with the fields of {t.cls}")
        ci = interp.syms.classes[t.cls]
        fields = {}
        machine = getattr(ci.decl, "machine", None)
        for fname, fi in ci.fields.items():
            if t.deid and fi.confidential:
                continue
            if machine is not None and fname in ("state", "history") and data.get(fname) is not None:
                # v2.24: a machine's state changes only through its events, never by sending it
                start = machine.states[0][0]
                if data[fname] != (start if fname == "state" else [start]):
                    raise ValueError(f"{where}.{fname}: a new {t.cls} starts in '{start}'; its state changes "
                                     "only through its events")
            if fname in data and data[fname] is not None:
                v = from_plain(interp, data[fname], fi.type, f"{where}.{fname}")
            elif fi.decl.default is not None:
                from .interpreter import Env
                v = interp.coerce(interp.eval(fi.decl.default, Env()), fi.type)
            else:
                raise ValueError(f"{where} has no '{fname}'")
            from .errors import PulseError
            from .interpreter import Env
            try:
                interp.check_limit(fi.decl, ci, fname, v, Env())
            except PulseError as err:
                raise ValueError(f"{where}: {err.diag.message}")
            fields[fname] = v
        inst = interp.new_instance(ci, fields)
        if t.deid:
            inst.deid = True
        return inst
    raise ValueError(f"{where}: cannot read JSON into {t}")
