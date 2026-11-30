"""Unit normalisation. Everything ends up in g, ml or count."""
from __future__ import annotations

import math
import re

BASE_UNITS = ("g", "ml", "count")

_FACTORS: dict[str, tuple[float, str]] = {
    # mass
    "g": (1, "g"), "gram": (1, "g"), "grams": (1, "g"),
    "kg": (1000, "g"), "kilogram": (1000, "g"), "kilograms": (1000, "g"),
    "mg": (0.001, "g"),
    "oz": (28.349523125, "g"), "ounce": (28.349523125, "g"), "ounces": (28.349523125, "g"),
    "lb": (453.59237, "g"), "lbs": (453.59237, "g"), "pound": (453.59237, "g"), "pounds": (453.59237, "g"),
    # volume
    "ml": (1, "ml"), "milliliter": (1, "ml"), "milliliters": (1, "ml"),
    "l": (1000, "ml"), "liter": (1000, "ml"), "liters": (1000, "ml"), "litre": (1000, "ml"),
    "tsp": (4.92892159375, "ml"), "teaspoon": (4.92892159375, "ml"), "teaspoons": (4.92892159375, "ml"),
    "tbsp": (14.78676478125, "ml"), "tablespoon": (14.78676478125, "ml"), "tablespoons": (14.78676478125, "ml"),
    "cup": (236.5882365, "ml"), "cups": (236.5882365, "ml"),
    "fl oz": (29.5735295625, "ml"), "floz": (29.5735295625, "ml"), "fl_oz": (29.5735295625, "ml"),
    "pint": (473.176473, "ml"), "pt": (473.176473, "ml"),
    "quart": (946.352946, "ml"), "qt": (946.352946, "ml"),
    "gallon": (3785.411784, "ml"), "gal": (3785.411784, "ml"),
    # count
    "count": (1, "count"), "ct": (1, "count"), "each": (1, "count"), "ea": (1, "count"),
    "pc": (1, "count"), "pcs": (1, "count"), "piece": (1, "count"), "pieces": (1, "count"),
    "unit": (1, "count"), "units": (1, "count"), "": (1, "count"),
    "dozen": (12, "count"), "dz": (12, "count"),
}


def _key(unit: str | None) -> str:
    u = (unit or "").strip().lower().rstrip(".")
    return re.sub(r"\s+", " ", u)


def is_known(unit: str | None) -> bool:
    return _key(unit) in _FACTORS


def normalize(quantity: float, unit: str | None) -> tuple[float, str]:
    """Convert (quantity, unit) into (quantity, base unit)."""
    key = _key(unit)
    if key not in _FACTORS:
        raise ValueError(f"unknown unit: {unit!r}")
    factor, base = _FACTORS[key]
    return float(quantity) * factor, base


def packages_needed(need: float, package_qty: float) -> int:
    """Whole packages needed to cover `need` (same unit). Tolerates float noise."""
    if need <= 0:
        return 0
    if package_qty <= 0:
        raise ValueError("package_qty must be positive")
    return max(1, math.ceil(need / package_qty - 1e-9))


def fmt_qty(quantity: float, unit: str) -> str:
    """Human friendly display, e.g. 1.5 kg, 750 g, 3 count."""
    if unit == "g" and quantity >= 1000:
        return f"{quantity / 1000:.2f}".rstrip("0").rstrip(".") + " kg"
    if unit == "ml" and quantity >= 1000:
        return f"{quantity / 1000:.2f}".rstrip("0").rstrip(".") + " l"
    if unit == "count":
        return f"{quantity:.1f}".rstrip("0").rstrip(".")
    return f"{quantity:.0f} {unit}"
