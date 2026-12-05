"""Conservative header evidence; no mappings, conversions or fitted exceptions."""
from __future__ import annotations

from functools import lru_cache
import re
import unicodedata

from .text_matching import normalize_text

UNIT_FEATURES = ("unit_both_known", "unit_equal", "unit_scale_difference", "unit_dimension_difference", "unit_one_known", "unit_ambiguous")
QUANTITY_FEATURES = ("quantity_both_known", "quantity_equal", "quantity_conflict", "quantity_one_known", "quantity_ambiguous",
    "qualifier_both_known", "qualifier_shared", "qualifier_conflict", "qualifier_one_known", "qualifier_missing_on_one_side", "qualifier_ambiguous")

UNIT_ALIASES = {
    "m": ("m", "meter", "meters", "metre", "metres"),
    "km": ("km", "kilometer", "kilometers", "kilometre", "kilometres"),
    "cm": ("cm", "centimeter", "centimeters", "centimetre", "centimetres"),
    "mm": ("mm", "millimeter", "millimeters", "millimetre", "millimetres"),
    "mi": ("mi", "mile", "miles"), "ft": ("ft", "foot", "feet"), "in": ("inch", "inches"),
    "kg": ("kg", "kilogram", "kilograms"), "g": ("g", "gram", "grams"), "lb": ("lb", "lbs", "pound", "pounds"),
}
QUALIFIERS = {
    "aggregation": {"total": ("total", "sum", "aggregate"), "mean": ("mean", "average", "avg"), "median": ("median",),
        "minimum": ("minimum", "min"), "maximum": ("maximum", "max")},
    "coverage": {"metro": ("metro", "metropolitan"), "urban": ("urban",), "rural": ("rural",), "city": ("city", "municipal")},
    "accounting": {"net": ("net",), "gross": ("gross",)},
}
LENGTH_WORDS = {"height", "width", "length", "depth", "distance", "elevation", "altitude", "diameter", "radius"}


@lru_cache(maxsize=4096)
def describe_header(raw):
    raw = unicodedata.normalize("NFKC", raw[:512])
    # Only unambiguous ontology separators; a bare slash may denote a unit ratio.
    local = raw.rsplit("#", 1)[-1]
    if "/" in local and (re.match(r"^[A-Z][A-Za-z]+/", local) or "://" in local):
        local = local.rstrip("/").rsplit("/", 1)[-1]
    words = normalize_text(local).split()
    tokens = set(words)
    density = "density" in tokens
    kinds = set()
    if density: kinds.add("density")
    if "area" in tokens: kinds.add("area")
    if tokens & LENGTH_WORDS: kinds.add("length")
    if "volume" in tokens: kinds.add("volume")
    if tokens & {"mass", "weight"}: kinds.add("mass")
    if not density and tokens & {"population", "count", "number", "headcount"}: kinds.add("count")
    if tokens & {"rate", "ratio", "percentage", "percent"}: kinds.add("rate")
    # Do not repair broken unit words or interpret unsupported compound rates.
    units, ambiguous_unit = set(), bool(re.search(r"[A-Za-z]\?[A-Za-z]", local) or "/" in local or "per" in tokens)
    for i, word in enumerate(words):
        for code, aliases in UNIT_ALIASES.items():
            match = re.fullmatch(r"([a-z]+)([23])?", word)
            if not match or match[1] not in aliases:
                continue
            power = int(match[2] or (words[i + 1] if i + 1 < len(words) and words[i + 1] in {"2", "3"} else "1"))
            if i and words[i - 1] in {"sq", "square", "squared"}: power = 2
            if i and words[i - 1] in {"cu", "cubic", "cubed"}: power = 3
            mass = code in {"kg", "g", "lb"}
            dimension = "mass" if mass else ("length", "area", "volume")[power - 1]
            # A naked M/G label is ambiguous; bracketed or measurement context is evidence.
            if match[1] in {"m", "g"} and power == 1 and not kinds and not re.search(r"[\[(]\s*" + re.escape(word) + r"\s*[\])]", local, re.I):
                ambiguous_unit = True
                continue
            if mass and power != 1:
                ambiguous_unit = True
                continue
            units.add((dimension, code + (str(power) if power != 1 else "")))
    if len(units) > 1: ambiguous_unit = True
    unit = next(iter(units)) if len(units) == 1 and not ambiguous_unit else None
    if not kinds and unit is not None:
        kinds.add(unit[0])
    qualifiers = tuple(frozenset(name for name, aliases in group.items() if tokens.intersection(aliases)) for group in QUALIFIERS.values())
    return {"unit": unit, "unit_ambiguous": ambiguous_unit,
        "quantity": next(iter(kinds)) if len(kinds) == 1 else None, "quantity_ambiguous": len(kinds) > 1,
        "qualifiers": qualifiers, "qualifier_ambiguous": any(len(group) > 1 for group in qualifiers)}


def measurement_vector(left, right, *, units, quantity):
    a, b = describe_header(left), describe_header(right)
    result = []
    if units:
        u, v = a["unit"], b["unit"]
        both = u is not None and v is not None
        result += [both, both and u == v, both and u[0] == v[0] and u != v,
            both and u[0] != v[0], (u is None) != (v is None), a["unit_ambiguous"] or b["unit_ambiguous"]]
    if quantity:
        u, v = a["quantity"], b["quantity"]
        both = u is not None and v is not None
        x, y = a["qualifiers"], b["qualifiers"]
        result += [both, both and u == v, both and u != v, (u is None) != (v is None),
            a["quantity_ambiguous"] or b["quantity_ambiguous"], any(x) and any(y),
            any(p & q for p, q in zip(x, y)), any(len(p) == len(q) == 1 and p != q for p, q in zip(x, y)),
            bool(any(x)) != bool(any(y)), any(bool(p) != bool(q) for p, q in zip(x, y)),
            a["qualifier_ambiguous"] or b["qualifier_ambiguous"]]
    return [float(value) for value in result]
