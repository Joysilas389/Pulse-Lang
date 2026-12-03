"""Clinical unit table and dimensional algebra.

A *unit map* is a dict from unit name to integer exponent, e.g. ``{"mg": 1, "kg": -1}``
for ``mg/kg``. Each unit name has a scale (relative to its SI-style base) and a
dimension vector over the base dimensions below. Dimensions are what the static
checker compares; scales are only needed at runtime for conversion.
"""
from __future__ import annotations

import math

from dataclasses import dataclass, field

# base dimensions
MASS, LENGTH, TIME, AMOUNT, IU, TEMP = "mass", "length", "time", "amount", "IU", "temperature"

_PRESSURE = {MASS: 1, LENGTH: -1, TIME: -2}

# name -> (scale to base, dimension vector)
_BUILTIN_UNITS: dict[str, tuple[float, dict[str, int]]] = {
    # mass
    "kg": (1.0, {MASS: 1}), "g": (1e-3, {MASS: 1}), "mg": (1e-6, {MASS: 1}),
    "mcg": (1e-9, {MASS: 1}), "ng": (1e-12, {MASS: 1}),
    # length
    "m": (1.0, {LENGTH: 1}), "cm": (1e-2, {LENGTH: 1}), "mm": (1e-3, {LENGTH: 1}),
    # volume
    "L": (1e-3, {LENGTH: 3}), "dL": (1e-4, {LENGTH: 3}), "mL": (1e-6, {LENGTH: 3}),
    "uL": (1e-9, {LENGTH: 3}),
    # time
    "s": (1.0, {TIME: 1}), "ms": (1e-3, {TIME: 1}), "min": (60.0, {TIME: 1}),
    "h": (3600.0, {TIME: 1}), "hours": (3600.0, {TIME: 1}), "hour": (3600.0, {TIME: 1}),
    "days": (86400.0, {TIME: 1}), "day": (86400.0, {TIME: 1}),
    "weeks": (604800.0, {TIME: 1}), "week": (604800.0, {TIME: 1}),
    # average lengths; use age_months()/age_years() for calendar ages
    "months": (2629800.0, {TIME: 1}), "month": (2629800.0, {TIME: 1}),
    "years": (31557600.0, {TIME: 1}), "year": (31557600.0, {TIME: 1}),
    # amount of substance
    "mol": (1.0, {AMOUNT: 1}), "mmol": (1e-3, {AMOUNT: 1}), "umol": (1e-6, {AMOUNT: 1}),
    # pressure
    "Pa": (1.0, dict(_PRESSURE)), "kPa": (1e3, dict(_PRESSURE)),
    "mmHg": (133.322, dict(_PRESSURE)), "cmH2O": (98.0665, dict(_PRESSURE)),
    # rates
    "bpm": (1 / 60, {TIME: -1}),
    # biological activity, temperature, ratios
    "IU": (1.0, {IU: 1}), "degC": (1.0, {TEMP: 1}), "percent": (0.01, {}),
    # counts, so that rates read naturally: 22 breaths/min, 110 beats/min (= 110 bpm)
    "breaths": (1.0, {}), "beats": (1.0, {}),
    # v2.20: UCUM codes that are also valid names, so values copied from lab and FHIR systems
    # can be written as they are: 250 ug (= mcg), 37.2 Cel (= degC), 6 wk, 3 mo
    "ug": (1e-9, {MASS: 1}), "Cel": (1.0, {TEMP: 1}),
    "wk": (604800.0, {TIME: 1}), "mo": (2629800.0, {TIME: 1}),
    # money: each currency is its own dimension, so cedis never silently mix with dollars
    "GHS": (1.0, {"GHS": 1}), "USD": (1.0, {"USD": 1}), "EUR": (1.0, {"EUR": 1}),
    "GBP": (1.0, {"GBP": 1}), "NGN": (1.0, {"NGN": 1}), "KES": (1.0, {"KES": 1}),
}
CURRENCIES = ("GHS", "USD", "EUR", "GBP", "NGN", "KES")


# ---- units a program declares itself (v2.7): unit gtt = 0.05 mL;  unit tablet; ----
# Each compile starts a fresh table. It is kept per thread (a contextvar) so that editor
# tools checking two programs at once don't see each other's units, and also as "the last
# compiled program's units" for threads that never compiled anything (pulse serve).
import contextvars as _cv

_custom_var: _cv.ContextVar = _cv.ContextVar("pulse_custom_units", default=None)
_last_custom: dict = {}


def _custom() -> dict:
    d = _custom_var.get()
    return _last_custom if d is None else d


def reset_custom_units() -> None:
    """Forget the units declared by the previously compiled program."""
    global _last_custom
    _last_custom = {}
    _custom_var.set(_last_custom)


def custom_units() -> dict:
    return dict(_custom())


def define_unit(name: str, scale: float, dims: dict) -> str | None:
    """Add a unit declared by the program. Returns an error message, or None."""
    if name in _BUILTIN_UNITS:
        return f"'{name}' is already a built-in unit"
    old = _custom().get(name)
    if old is not None and (abs(old[0] - scale) > 1e-12 * max(abs(scale), 1e-300) or old[1] != dims):
        return f"unit '{name}' is declared twice with different sizes"
    _custom()[name] = (scale, dict(dims))
    return None


class _UnitTable(dict):
    """The built-in units plus the units the program declared. Reads like a dict."""

    def _all(self) -> dict:
        c = _custom()
        return {**_BUILTIN_UNITS, **c} if c else _BUILTIN_UNITS

    def __getitem__(self, k):
        try:
            return _BUILTIN_UNITS[k]
        except KeyError:
            return _custom()[k]

    def __contains__(self, k) -> bool:
        return k in _BUILTIN_UNITS or k in _custom()

    def get(self, k, default=None):
        return self[k] if k in self else default

    def __iter__(self):
        return iter(self._all())

    def __len__(self) -> int:
        return len(self._all())

    def keys(self):
        return self._all().keys()

    def values(self):
        return self._all().values()

    def items(self):
        return self._all().items()

    def __repr__(self) -> str:
        return repr(self._all())


UNITS = _UnitTable()

# Friendly names for common dimension vectors (used in error messages).
_DIM_NAMES = {
    (): "dimensionless",
    ((MASS, 1),): "mass",
    ((LENGTH, 1),): "length",
    ((LENGTH, 3),): "volume",
    ((TIME, 1),): "time",
    ((TIME, -1),): "frequency",
    ((AMOUNT, 1),): "amount",
    ((LENGTH, -3), (AMOUNT, 1)): "concentration (amount/volume)",
    ((LENGTH, -3), (MASS, 1)): "mass concentration",
    ((LENGTH, -1), (MASS, 1), (TIME, -2)): "pressure",
    ((MASS, 1), (TIME, -1)): "mass rate",
    ((LENGTH, 3), (TIME, -1)): "flow rate",
    ((LENGTH, -2), (MASS, 1)): "mass/area",
    ((IU, 1),): "biological activity",
    ((TEMP, 1),): "temperature",
    **{((c, 1),): f"money ({c})" for c in ("GHS", "USD", "EUR", "GBP", "NGN", "KES")},
}

Dims = tuple  # canonical sorted tuple of (base, exp)


def is_unit(name: str) -> bool:
    return name in UNITS


def dims_of(umap: dict[str, int]) -> Dims:
    acc: dict[str, int] = {}
    for name, exp in umap.items():
        for base, e in UNITS[name][1].items():
            acc[base] = acc.get(base, 0) + e * exp
    return tuple(sorted((b, e) for b, e in acc.items() if e != 0))


def scale_of(umap: dict[str, int]) -> float:
    s = 1.0
    for name, exp in umap.items():
        s *= UNITS[name][0] ** exp
    return s


def dim_name(d: Dims) -> str:
    if d in _DIM_NAMES:
        return _DIM_NAMES[d]
    return "·".join(f"{b}^{e}" if e != 1 else b for b, e in d)


def format_units(umap: dict[str, int]) -> str:
    num = [(n, e) for n, e in umap.items() if e > 0]
    den = [(n, -e) for n, e in umap.items() if e < 0]

    def part(items):
        return "*".join(n if e == 1 else f"{n}^{e}" for n, e in items)

    if not num and not den:
        return ""
    if not den:
        return part(num)
    top = part(num) if num else "1"
    # mL/kg/h, not mL/kg*h (which reads as (mL/kg)*h); this is also how Pulse parses it
    return top + "".join("/" + (n if e == 1 else f"{n}^{e}") for n, e in den)


def combine(a: dict[str, int], b: dict[str, int], sign: int = 1) -> tuple[dict[str, int], float]:
    """Multiply (sign=1) or divide (sign=-1) unit maps.

    Returns the simplified unit map and a numeric factor that must be applied to
    the raw product of magnitudes (non-1 only when mixed units of the same
    dimension cancel, e.g. g * mg/kg -> mg with factor 1e-3).
    """
    out = dict(a)
    for n, e in b.items():
        out[n] = out.get(n, 0) + sign * e
    out = {n: e for n, e in out.items() if e != 0}
    factor = 1.0
    # cancel a positive and a negative unit that share a single dimension
    changed = True
    while changed:
        changed = False
        pos = [n for n, e in out.items() if e > 0]
        neg = [n for n, e in out.items() if e < 0]
        for p in pos:
            for q in neg:
                # never cancel inside one operand: mg/kg stays a ratio, only kg * (mg/kg) cancels
                same_side = (a.get(p, 0) > 0 and a.get(q, 0) < 0) or \
                            (sign * b.get(p, 0) > 0 and sign * b.get(q, 0) < 0)
                if UNITS[p][1] == UNITS[q][1] and not same_side:
                    k = min(out[p], -out[q])
                    factor *= (UNITS[p][0] / UNITS[q][0]) ** k
                    out[p] -= k
                    out[q] += k
                    out = {n: e for n, e in out.items() if e != 0}
                    changed = True
                    break
            if changed:
                break
    return out, factor


def round_half_up(v: float, digits: int = 0) -> float:
    """Round as people do on paper: 2.5 -> 3, 244.5 -> 245, -2.5 -> -3 (not Python's 2.5 -> 2)."""
    from decimal import ROUND_HALF_UP, Decimal
    if not math.isfinite(v) or abs(v) >= 1e15:
        return v                    # no digits after the point to round (and Decimal would overflow)
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(repr(v)).quantize(q, rounding=ROUND_HALF_UP))


def _fmt_num(v: float) -> str:
    if not math.isfinite(v):
        return f"{v:g}"
    v = float(f"{v:.12g}")          # drop float noise (0.0012499999999 is 0.00125), as the Rust engine does
    r = round(v)
    if r != v and abs(v - r) <= 1e-9 * abs(v):   # float noise: 1000088.0000000001 is 1000088
        v = float(r)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return f"{v:.4g}" if abs(v) < 1e-3 or abs(v) >= 1e6 else f"{round(v, 4):g}"


@dataclass
class Quantity:
    """Runtime value of a dimensioned number. ``value`` is expressed in ``units``."""
    value: float
    units: dict[str, int] = field(default_factory=dict)
    tag: str | None = None   # nominal clinical type, e.g. "SystolicBP"

    def convert(self, target: dict[str, int]) -> "Quantity":
        if dims_of(target) != dims_of(self.units):
            raise ValueError("incompatible units")
        v = self.value * scale_of(self.units) / scale_of(target)
        return Quantity(v, dict(target), self.tag)

    def si(self) -> float:
        return self.value * scale_of(self.units)

    def __str__(self) -> str:
        u = format_units(self.units)
        return f"{_fmt_num(self.value)} {u}".rstrip() if u else _fmt_num(self.value)


# v2.20: the UCUM spellings above are aliases, not offered again where a list of units is shown
UCUM_ALIASES = {"ug", "Cel", "wk", "mo"}
