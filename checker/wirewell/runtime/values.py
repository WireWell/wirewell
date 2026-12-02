# SPDX-License-Identifier: Apache-2.0
"""Values: text joining with `&`, numbers with units, and the spreadsheet functions (SUM, ROUND, IF, ...)."""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal

from wirewell.runtime.problems import UnitMismatch, WrongValue

# ---------------------------------------------------------------- text

def as_text(value: object) -> str:
    """How a value reads when joined into text, as a spreadsheet shows it: 2 not 2.0, Yes not True."""
    if value is None:
        raise WrongValue("A value joined into this text is missing. Check it first: `if x is missing`.")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        if math.isfinite(value) and value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return format(value, ".15g")
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def join_text(*parts: object) -> str:
    """`"Hello " & name` -> join_text("Hello ", name)."""
    return "".join(as_text(p) for p in parts)


# ---------------------------------------------------------------- units

# word -> (dimension, size in that dimension's base unit). Words not listed are their own unit (photos, dollars).
_UNITS: dict[str, tuple[str, float]] = {
    "millimeter": ("length", 0.001), "centimeter": ("length", 0.01), "meter": ("length", 1.0),
    "kilometer": ("length", 1000.0), "inch": ("length", 0.0254), "foot": ("length", 0.3048),
    "yard": ("length", 0.9144), "mile": ("length", 1609.344),
    "gram": ("mass", 0.001), "kilogram": ("mass", 1.0), "ounce": ("mass", 0.028349523125),
    "pound": ("mass", 0.45359237), "ton": ("mass", 907.18474),
    "second": ("time", 1.0), "minute": ("time", 60.0), "hour": ("time", 3600.0), "day": ("time", 86400.0),
    "week": ("time", 604800.0),
    "liter": ("volume", 0.001), "gallon": ("volume", 0.003785411784),
}
_SINGULAR = {"inches": "inch", "feet": "foot", "foot": "foot", "pounds": "pound", "lbs": "pound", "lb": "pound",
             "ounces": "ounce", "oz": "ounce", "millimeters": "millimeter", "centimeters": "centimeter",
             "meters": "meter", "kilometers": "kilometer", "yards": "yard", "miles": "mile", "grams": "gram",
             "kilograms": "kilogram", "tons": "ton", "seconds": "second", "minutes": "minute", "hours": "hour",
             "days": "day", "weeks": "week", "liters": "liter", "gallons": "gallon"}
_PLURAL = {"inch": "inches", "foot": "feet"}
_POWERS = {"square": 2, "cubic": 3}


def _singular(word: str) -> str:
    if word in _SINGULAR:
        return _SINGULAR[word]
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def _plural(word: str) -> str:
    return _PLURAL.get(word, word + "s")


def parse_unit(text: str) -> Counter:
    """"pounds per cubic foot" -> {pound: 1, foot: -3}."""
    unit: Counter = Counter()
    sign, power = 1, 1
    for word in text.lower().split():
        if word == "per":
            sign = -1
        elif word in _POWERS:
            power = _POWERS[word]
        else:
            unit[_singular(word)] += sign * power
            power = 1
    return Counter({k: v for k, v in unit.items() if v})


def _unit_words(unit: Counter, value: float) -> str:
    def name(word: str, power: int, plural: bool) -> str:
        prefix = {2: "square ", 3: "cubic "}.get(power, "")
        suffix = f"^{power}" if power > 3 else ""
        return prefix + (_plural(word) if plural else word) + suffix
    one = abs(value) == 1
    top = [name(w, p, not one) for w, p in sorted(unit.items()) if p > 0]
    bottom = [name(w, -p, False) for w, p in sorted(unit.items()) if p < 0]
    text = " ".join(top) or "1"
    return text + "".join(f" per {b}" for b in bottom)


def _dimension(unit: Counter) -> Counter:
    dims: Counter = Counter()
    for word, power in unit.items():
        dims[_UNITS.get(word, (word, 1.0))[0]] += power
    return Counter({k: v for k, v in dims.items() if v})


def _scale(unit: Counter) -> float:
    return math.prod(_UNITS.get(w, (w, 1.0))[1] ** p for w, p in unit.items())


class Quantity:
    """A number with its unit: `18.5 inches` -> Quantity(18.5, "inches"). Adding inches to pounds is an error."""

    __slots__ = ("value", "unit")

    def __init__(self, value: float, unit: str | Counter):
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "unit", parse_unit(unit) if isinstance(unit, str) else Counter(unit))

    def __setattr__(self, name, value):
        raise WrongValue("A value can't be changed after it's made.")

    def words(self) -> str:
        return _unit_words(self.unit, self.value)

    def __str__(self) -> str:
        return f"{as_text(self.value)} {self.words()}"

    __repr__ = __str__

    def _same(self, other: object, doing: str) -> float:
        """`other`'s value in this quantity's unit, converting inches to feet and so on."""
        if not isinstance(other, Quantity):
            if other == 0:
                return 0
            raise UnitMismatch(f"Can't {doing} {self.words()} and a plain number. Give the number a unit.")
        if self.unit == other.unit:
            return other.value
        if _dimension(self.unit) != _dimension(other.unit):
            raise UnitMismatch(f"Can't {doing} {self.words()} and {other.words()}: they measure different things.")
        return other.value * _scale(other.unit) / _scale(self.unit)

    def __add__(self, other):
        return Quantity(self.value + self._same(other, "add"), self.unit)

    __radd__ = __add__  # SUM starts from 0

    def __sub__(self, other):
        return Quantity(self.value - self._same(other, "subtract"), self.unit)

    def __rsub__(self, other):
        return Quantity(self._same(other, "subtract") - self.value, self.unit)

    def __neg__(self):
        return Quantity(-self.value, self.unit)

    def __abs__(self):
        return Quantity(abs(self.value), self.unit)

    def __mul__(self, other):
        if isinstance(other, Quantity):
            unit = self.unit + Counter()
            for w, p in other.unit.items():
                unit[w] += p
            return _simplify(self.value * other.value, unit)
        if isinstance(other, (int, float, Decimal)) and not isinstance(other, bool):
            return Quantity(self.value * other, self.unit)
        raise WrongValue(f"Can't multiply {self} by {as_text(other)}.")

    __rmul__ = __mul__

    def __truediv__(self, other):
        if isinstance(other, Quantity):
            unit = Counter(self.unit)
            for w, p in other.unit.items():
                unit[w] -= p
            return _simplify(self.value / other.value, unit)
        return Quantity(self.value / other, self.unit)

    def __rtruediv__(self, other):
        return _simplify(other / self.value, Counter({w: -p for w, p in self.unit.items()}))

    def _cmp(self, other) -> tuple[float, float]:
        return self.value, self._same(other, "compare")

    def __eq__(self, other):
        if not isinstance(other, Quantity):
            return False
        try:
            a, b = self._cmp(other)
        except UnitMismatch:
            return False
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)

    def __hash__(self):
        return hash((round(self.value * _scale(self.unit), 9), tuple(sorted(_dimension(self.unit).items()))))

    def __lt__(self, other):
        a, b = self._cmp(other)
        return a < b

    def __le__(self, other):
        a, b = self._cmp(other)
        return a <= b

    def __gt__(self, other):
        a, b = self._cmp(other)
        return a > b

    def __ge__(self, other):
        a, b = self._cmp(other)
        return a >= b

    def __round__(self, digits=0):
        return Quantity(ROUND(self.value, digits), self.unit)


def _simplify(value: float, unit: Counter) -> Quantity | float:
    """Cancel units that measure the same thing (cubic feet x pounds per cubic foot -> pounds)."""
    unit = Counter({k: v for k, v in unit.items() if v})
    by_dim: dict[str, list[str]] = {}
    for w in unit:
        by_dim.setdefault(_UNITS.get(w, (w, 1.0))[0], []).append(w)
    for words in by_dim.values():
        keep = words[0]
        for w in words[1:]:
            value *= _scale(Counter({w: unit[w]})) / _scale(Counter({keep: unit[w]}))
            unit[keep] += unit.pop(w)
    unit = Counter({k: v for k, v in unit.items() if v})
    return Quantity(value, unit) if unit else value


# ---------------------------------------------------------------- spreadsheet functions

def _flat(values) -> list:
    out = []
    for v in values:
        records = getattr(v, "__ww_records__", None)
        if callable(records):  # a whole table: COUNT(Payments) counts its records
            v = records()
        if isinstance(v, (list, tuple)):
            out.extend(_flat(v))
        else:
            out.append(v)
    return out


def _numbers(values, name: str) -> list:
    nums = [v for v in _flat(values) if v is not None]
    for v in nums:
        if isinstance(v, bool) or not isinstance(v, (int, float, Decimal, Quantity)):
            raise WrongValue(f"{name} needs numbers, but got {as_text(v)!r}.")
    return nums


def SUM(*values):
    return sum(_numbers(values, "SUM"), 0)


def COUNT(*values):
    """COUNT(Photos where sent = No) is how many records match. COUNT(a, b, c) counts the ones that aren't missing."""
    return sum(1 for v in _flat(values) if v is not None)


def AVERAGE(*values):
    nums = _numbers(values, "AVERAGE")
    if not nums:
        raise WrongValue("AVERAGE of nothing: there are no numbers to average.")
    return sum(nums, 0) / len(nums)


def MIN(*values):
    nums = _numbers(values, "MIN")
    return min(nums) if nums else None


def MAX(*values):
    nums = _numbers(values, "MAX")
    return max(nums) if nums else None


def _round(value, digits, mode):
    if isinstance(value, Quantity):
        return Quantity(_round(value.value, digits, mode), value.unit)
    if value is None:
        raise WrongValue("ROUND of a missing value.")
    digits = int(digits)
    exact = Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=mode)
    if isinstance(value, Decimal):
        return exact
    return int(exact) if digits <= 0 or isinstance(value, int) else float(exact)


def ROUND(value, digits=0):
    """Rounds halves away from zero, as spreadsheets do: ROUND(2.5, 0) = 3."""
    return _round(value, digits, ROUND_HALF_UP)


def ROUNDUP(value, digits=0):
    return _round(value, digits, ROUND_UP)  # away from zero, as spreadsheets do


def ROUNDDOWN(value, digits=0):
    return _round(value, digits, ROUND_DOWN)  # toward zero


def ABS(value):
    return abs(value)


def IF(condition, when_yes, when_no=False):
    return when_yes if condition else when_no


def AND(*conditions):
    return all(conditions)


def OR(*conditions):
    return any(conditions)


def NOT(condition):
    return not condition


def _text(value, name: str) -> str:
    if not isinstance(value, str):
        raise WrongValue(f"{name} needs text, but got {as_text(value)!r}.")
    return value


def LEN(text):
    return len(_text(text, "LEN"))


def UPPER(text):
    return _text(text, "UPPER").upper()


def LOWER(text):
    return _text(text, "LOWER").lower()


def PROPER(text):
    return _text(text, "PROPER").title()


def TRIM(text):
    return " ".join(_text(text, "TRIM").split())


def LEFT(text, count=1):
    return _text(text, "LEFT")[: int(count)]


def RIGHT(text, count=1):
    return _text(text, "RIGHT")[-int(count):] if int(count) else ""


def MID(text, start, count):
    start = int(start) - 1  # spreadsheets count from 1
    return _text(text, "MID")[start: start + int(count)]


def CONCAT(*parts):
    return join_text(*parts)


def LINES(*lines):
    """Text over several lines, one value per line: `LINES("first line", "    an indented line")`."""
    return "\n".join(join_text(line) for line in lines)


FUNCTIONS = {f.__name__: f for f in (SUM, COUNT, AVERAGE, MIN, MAX, ROUND, ROUNDUP, ROUNDDOWN, ABS, IF, AND, OR, NOT,
                                     LEN, UPPER, LOWER, PROPER, TRIM, LEFT, RIGHT, MID, CONCAT, LINES)}
