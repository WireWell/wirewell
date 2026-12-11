# SPDX-License-Identifier: Apache-2.0
"""Values: text joining with `&`, numbers with units, and the spreadsheet functions (SUM, ROUND, IF, ...)."""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from decimal import (ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP,
                     Context, Decimal, InvalidOperation)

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
    if isinstance(value, Money):
        return value.text()
    return str(value)


def join_text(*parts: object) -> str:
    """`"Hello " & name` -> join_text("Hello ", name)."""
    return "".join(as_text(p) for p in parts)


# ---------------------------------------------------------------- money

_EXACT = Context(prec=50)          # money arithmetic: far more digits than any amount needs, and never a float
_LARGEST_SAFE_FLOAT = 10 ** 13     # past this, a float can't hold every cent, so it's refused as money
_CENT = Decimal("0.01")


def exact(value, doing: str = "use") -> Decimal:
    """A number as an exact decimal. A float counts only as the digits it was written with (12.5, not 12.4999...)."""
    if isinstance(value, Money):
        return value.amount
    if isinstance(value, bool) or value is None:
        raise WrongValue(f"Can't {doing} {'a missing value' if value is None else 'Yes/No'} as an amount.")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise WrongValue(f"Can't {doing} {value} as an amount.")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or abs(value) >= _LARGEST_SAFE_FLOAT:
            raise WrongValue(f"Can't {doing} {value!r} as an exact amount: it's too large to hold every cent.")
        return Decimal(repr(value))
    raise WrongValue(f"Can't {doing} {as_text(value)!r} as an amount: it isn't a number.")


class Money:
    """An exact amount of money. Adding, subtracting and multiplying never lose a cent: there's no float inside.

    Working figures may run past the cent (a fee of 1.2375). Before money is saved, shown, sent or turned into cents,
    it has to be a whole number of cents, so the rounding is always written down: ROUND(fee, 2, "halves to even").
    """

    __slots__ = ("amount",)

    def __init__(self, amount):
        if isinstance(amount, str):  # from Python: Money("12.50"), exactly as written
            try:
                amount = Decimal(amount.strip())
            except InvalidOperation:
                raise WrongValue(f"{amount!r} isn't an amount. In a sheet, use MONEY(\"1,234.56\").") from None
        value = exact(amount, "make money from")
        object.__setattr__(self, "amount", value.copy_abs() if value == 0 else value)  # never "-0.00"

    def __setattr__(self, name, value):
        raise WrongValue("An amount of money can't be changed after it's made. Work out a new one.")

    def __reduce__(self):
        return (Money, (self.amount,))

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    # -------------------------------------------------------------- reading it

    def whole_cents(self) -> bool:
        return self.amount == self.amount.quantize(_CENT, rounding=ROUND_DOWN)

    def _cents_only(self, doing: str) -> Decimal:
        if not self.whole_cents():
            raise WrongValue(f"{self.amount.normalize():f} isn't a whole number of cents, so it can't be {doing} yet. "
                             'Round it first, and say how: ROUND(amount, 2, "halves to even").')
        return self.amount.quantize(_CENT)

    @property
    def cents(self) -> int:
        """`fee.cents`: the amount in whole cents, 1234.56 -> 123456."""
        return int(self._cents_only("turned into cents") * 100)

    def text(self) -> str:
        """1234.5 -> "1,234.50", and -1234.5 -> "-1,234.50"."""
        return f"{self._cents_only('shown'):,.2f}"

    def stored(self) -> str:
        """How it's saved: "1234.50", always to the cent."""
        return f"{self._cents_only('saved'):.2f}"

    def __str__(self):
        return self.text() if self.whole_cents() else f"{self.amount.normalize():f}"

    def __repr__(self):
        return f"Money({str(self.amount)!r})"

    # -------------------------------------------------------------- arithmetic

    def _money(self, other, doing: str) -> Decimal:
        if isinstance(other, Money):
            return other.amount
        if not isinstance(other, bool) and other == 0:
            return Decimal(0)  # SUM starts from 0
        raise WrongValue(f"Can't {doing} money and a plain number ({as_text(other)}). "
                         "Make it money first: MONEY(5) or MONEY(\"5.00\").")

    def __add__(self, other):
        return Money(_EXACT.add(self.amount, self._money(other, "add")))

    __radd__ = __add__

    def __sub__(self, other):
        return Money(_EXACT.subtract(self.amount, self._money(other, "subtract")))

    def __rsub__(self, other):
        return Money(_EXACT.subtract(self._money(other, "subtract"), self.amount))

    def __mul__(self, other):
        if isinstance(other, Money):
            raise WrongValue("Can't multiply money by money. Multiply it by a number or a rate.")
        return Money(_EXACT.multiply(self.amount, exact(other, "multiply money by")))

    __rmul__ = __mul__

    def __truediv__(self, other):
        if isinstance(other, Money):  # how many times one amount goes into another: a plain number
            if other.amount == 0:
                raise WrongValue("Can't divide by zero dollars.")
            return _EXACT.divide(self.amount, other.amount)
        divisor = exact(other, "divide money by")
        if divisor == 0:
            raise WrongValue("Can't divide money by zero.")
        return Money(_EXACT.divide(self.amount, divisor))

    def __rtruediv__(self, other):
        raise WrongValue("Can't divide a number by money.")

    def __neg__(self):
        return Money(-self.amount)

    def __pos__(self):
        return self

    def __abs__(self):
        return Money(abs(self.amount))

    # -------------------------------------------------------------- comparing

    def _compared(self, other) -> Decimal:
        if isinstance(other, Money):
            return other.amount
        return exact(other, "compare money with")

    def __eq__(self, other):
        if isinstance(other, Money):
            return self.amount == other.amount
        if isinstance(other, (int, float, Decimal)) and not isinstance(other, bool):
            try:
                return self.amount == exact(other)
            except WrongValue:
                return False
        return False

    def __hash__(self):
        return hash(self.amount)

    def __lt__(self, other):
        return self.amount < self._compared(other)

    def __le__(self, other):
        return self.amount <= self._compared(other)

    def __gt__(self, other):
        return self.amount > self._compared(other)

    def __ge__(self, other):
        return self.amount >= self._compared(other)

    def __bool__(self):
        return self.amount != 0


_AMOUNT_TEXT = re.compile(r"[+-]?\d+(\.\d{1,2})?")


def MONEY(value):
    """An exact amount: MONEY("1,234.56"), MONEY("(250.00)") for -250, MONEY("$12"), MONEY(12.50), MONEY(5)."""
    if isinstance(value, Money):
        return value
    if isinstance(value, str):
        text = value.strip().replace(",", "").replace("$", "").replace(" ", "")
        negative = False
        if text.startswith("(") and text.endswith(")"):
            text, negative = text[1:-1], True
        elif text.endswith("-") and not text.startswith(("-", "+")):
            text, negative = text[:-1], True  # some statements write credits as 250.00-
        if not _AMOUNT_TEXT.fullmatch(text):
            raise WrongValue(f"{value!r} isn't an amount of money. Write it like \"1,234.56\" or \"(250.00)\".")
        amount = Decimal(text)
        return Money(-amount if negative else amount)
    amount = Money(value)
    if not amount.whole_cents():
        shown = repr(value) if isinstance(value, float) else as_text(value)
        raise WrongValue(f"{shown} isn't a whole number of cents. Money is made from amounts like 12.50; "
                         "multiply money by a rate instead, then ROUND it.")
    return amount


def CENTS(count):
    """MONEY from a whole number of cents: CENTS(123456) is 1,234.56. `fee.cents` goes the other way."""
    if isinstance(count, bool) or not isinstance(count, int):
        if isinstance(count, (float, Decimal)) and exact(count) == exact(count).to_integral_value():
            count = int(exact(count))
        else:
            raise WrongValue(f"CENTS needs a whole number of cents, not {as_text(count)}.")
    return Money(_EXACT.divide(Decimal(count), Decimal(100)))


# How to round, named by what happens to a half. The default is how spreadsheets round.
ROUNDING = {
    "halves away from zero": ("half", ROUND_HALF_UP, ROUND_HALF_UP),           # 2.5 -> 3, -2.5 -> -3
    "halves toward zero": ("half", ROUND_HALF_DOWN, ROUND_HALF_DOWN),          # 2.5 -> 2, -2.5 -> -2
    "halves to even": ("half", ROUND_HALF_EVEN, ROUND_HALF_EVEN),              # 2.5 -> 2, 3.5 -> 4 (banker's)
    "halves toward positive": ("half", ROUND_HALF_UP, ROUND_HALF_DOWN),        # 2.5 -> 3, -2.5 -> -2 (JavaScript)
    "halves toward negative": ("half", ROUND_HALF_DOWN, ROUND_HALF_UP),        # 2.5 -> 2, -2.5 -> -3
    "away from zero": ("all", ROUND_UP, ROUND_UP),                             # 2.1 -> 3, -2.1 -> -3
    "toward zero": ("all", ROUND_DOWN, ROUND_DOWN),                            # 2.9 -> 2, -2.9 -> -2
    "toward positive": ("all", ROUND_CEILING, ROUND_CEILING),                  # 2.1 -> 3, -2.9 -> -2
    "toward negative": ("all", ROUND_FLOOR, ROUND_FLOOR),                      # 2.9 -> 2, -2.1 -> -3
}
_AMBIGUOUS = {"halves up", "half up", "halves down", "half down", "up", "down", "round half up", "nearest"}


def _rounding_mode(how: str, value: Decimal) -> str:
    if not isinstance(how, str):
        raise WrongValue('Say how to round in words, e.g. ROUND(amount, 2, "halves to even").')
    key = " ".join(how.lower().replace("half ", "halves ").split())
    if key in ROUNDING:
        _, positive, negative = ROUNDING[key]
        return negative if value < 0 else positive
    if how.lower().strip() in _AMBIGUOUS:
        raise WrongValue(f'"{how}" means different things for amounts below zero. Say which: "halves away from zero" '
                         '(-2.5 -> -3, as spreadsheets do) or "halves toward positive" (-2.5 -> -2, as JavaScript does).')
    raise WrongValue(f'WireWell doesn\'t know how to round "{how}". Use one of: {", ".join(ROUNDING)}.')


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
        if isinstance(v, bool) or not isinstance(v, (int, float, Decimal, Quantity, Money)):
            raise WrongValue(f"{name} needs numbers, but got {as_text(v)!r}.")
    return nums


def SUM(*values):
    nums = _numbers(values, "SUM")
    _no_mixing(nums, "SUM")
    return sum(nums, 0)


def COUNT(*values):
    """COUNT(Photos where sent = No) is how many records match. COUNT(a, b, c) counts the ones that aren't missing."""
    return sum(1 for v in _flat(values) if v is not None)


def AVERAGE(*values):
    nums = _numbers(values, "AVERAGE")
    _no_mixing(nums, "AVERAGE")
    if not nums:
        raise WrongValue("AVERAGE of nothing: there are no numbers to average.")
    return sum(nums, 0) / len(nums)


def MIN(*values):
    nums = _numbers(values, "MIN")
    return min(nums) if nums else None


def MAX(*values):
    nums = _numbers(values, "MAX")
    return max(nums) if nums else None


def _round(value, digits, how):
    if isinstance(value, Quantity):
        return Quantity(_round(value.value, digits, how), value.unit)
    if value is None:
        raise WrongValue("ROUND of a missing value.")
    digits = int(digits)
    number = exact(value, "round")
    mode = _rounding_mode(how, number)
    try:
        rounded = number.quantize(Decimal(1).scaleb(-digits), rounding=mode, context=_EXACT)
    except InvalidOperation:
        raise WrongValue(f"Can't round {as_text(value)} to {digits} places.") from None
    if isinstance(value, Money):
        return Money(rounded)
    if isinstance(value, Decimal):
        return rounded
    return int(rounded) if digits <= 0 or isinstance(value, int) else float(rounded)


def ROUND(value, digits=0, how="halves away from zero"):
    """Rounds halves away from zero, as spreadsheets do: ROUND(2.5, 0) = 3. Say another way in words:
    ROUND(fee, 2, "halves to even"), ROUND(fee, 2, "halves toward positive") (as JavaScript's Math.round does)."""
    return _round(value, digits, how)


def ROUNDUP(value, digits=0):
    return _round(value, digits, "away from zero")  # as spreadsheets do


def ROUNDDOWN(value, digits=0):
    return _round(value, digits, "toward zero")


def ABS(value):
    return abs(value)


def _no_mixing(nums: list, name: str) -> None:
    if any(isinstance(n, Money) for n in nums) and not all(isinstance(n, Money) for n in nums):
        raise WrongValue(f"{name} mixes money with plain numbers. Make them all money, or all numbers.")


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


def FIND(part, text, start=1):
    """Where `part` first appears in `text`, counting from 1, matching capitals exactly. 0 if it isn't there."""
    at = _text(text, "FIND").find(_text(part, "FIND"), max(int(start), 1) - 1)
    return at + 1


def SEARCH(part, text, start=1):
    """Like FIND, but capitals don't matter: SEARCH("amazon", "AMAZON MKTPL") is 1."""
    at = _text(text, "SEARCH").casefold().find(_text(part, "SEARCH").casefold(), max(int(start), 1) - 1)
    return at + 1


def CONTAINS(text, part):
    """Yes if `part` appears anywhere in `text`, whatever the capitals."""
    return _text(part, "CONTAINS").casefold() in _text(text, "CONTAINS").casefold()


def STARTS_WITH(text, part):
    """Yes if `text` begins with `part`, whatever the capitals."""
    return _text(text, "STARTS_WITH").casefold().startswith(_text(part, "STARTS_WITH").casefold())


def ENDS_WITH(text, part):
    """Yes if `text` ends with `part`, whatever the capitals."""
    return _text(text, "ENDS_WITH").casefold().endswith(_text(part, "ENDS_WITH").casefold())


def SUBSTITUTE(text, old, new, which=None):
    """Replace `old` with `new`: every time, or only the `which`-th time (counting from 1)."""
    text, old, new = _text(text, "SUBSTITUTE"), _text(old, "SUBSTITUTE"), join_text(new)
    if not old:
        raise WrongValue("SUBSTITUTE needs some text to look for.")
    if which is None:
        return text.replace(old, new)
    at = -1
    for _ in range(int(which)):
        at = text.find(old, at + 1)
        if at < 0:
            return text
    return text[:at] + new + text[at + len(old):]


def SPLIT(text, separator=None):
    """Text into a list: SPLIT("a, b", ", ") is ["a", "b"]. With no separator, it splits at spaces."""
    text = _text(text, "SPLIT")
    if separator is None:
        return text.split()
    if not _text(separator, "SPLIT"):
        raise WrongValue("SPLIT needs a separator, or none at all to split at spaces.")
    return text.split(separator)


def JOIN(items, separator=", "):
    """A list into text: JOIN(["a", "b"], " and ") is "a and b"."""
    return _text(separator, "JOIN").join(join_text(i) for i in _flat([items]))


# PARTS: the kinds a {slot} may be, as patterns. Anything else in a template is matched as written.
_SLOT_KINDS = {
    "text": r".+?",
    "word": r"\S+",
    "digits": r"\d+",
    "number": r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?",
    "money": r"\(?[+-]?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?\)?-?",
}
_PIECE = re.compile(r"\{\{|\}\}|\{([A-Za-z][A-Za-z0-9_]*)(?::([a-z]+))?\}")
_TEMPLATES: dict[str, tuple[re.Pattern, dict[str, str]]] = {}


def _template(template: str) -> tuple[re.Pattern, dict[str, str]]:
    """`"{day:digits}/{month} {{total}}"` -> an anchored pattern, and each part's kind. `{{` and `}}` are braces."""
    if template in _TEMPLATES:
        return _TEMPLATES[template]
    pattern, kinds, literal, at = [], {}, [], 0
    for piece in _PIECE.finditer(template):
        literal.append(template[at:piece.start()])
        at = piece.end()
        if piece.group(0) in ("{{", "}}"):
            literal.append(piece.group(0)[0])
            continue
        pattern.append(_literal_pattern("".join(literal)))
        literal = []
        name, kind = piece.group(1), piece.group(2) or "text"
        if kind not in _SLOT_KINDS:
            raise WrongValue(f"PARTS doesn't know `{{{name}:{kind}}}`. Use one of: {', '.join(_SLOT_KINDS)}.")
        if name in kinds:
            raise WrongValue(f"PARTS: the name `{name}` is used twice. Give each part its own name.")
        kinds[name] = kind
        pattern.append(f"(?P<{name}>{_SLOT_KINDS[kind]})")
    literal.append(template[at:])
    pattern.append(_literal_pattern("".join(literal)))
    if not kinds:
        raise WrongValue('PARTS needs at least one {name} to pick out, e.g. "{day}/{month} {merchant} {amount:money}".')
    if len(kinds) > 12:
        raise WrongValue("PARTS takes at most 12 parts in one template.")
    compiled = (re.compile("".join(pattern), re.IGNORECASE), kinds)
    _TEMPLATES[template] = compiled
    return compiled


def _literal_pattern(text: str) -> str:
    """Written text matches itself, capitals aside; any run of spaces matches any run of spaces."""
    pieces = [re.escape(piece) for piece in re.split(r"\s+", text)]
    return r"\s+".join(pieces)


def PARTS(text, template):
    """Pick named parts out of one line of text, or missing if it doesn't fit:

        PARTS("03/14 AMAZON MKTPL 1,234.56", "{month:digits}/{day:digits} {merchant} {amount:money}")
        -> month "03", day "14", merchant "AMAZON MKTPL", amount MONEY("1,234.56")

    A part is any text unless it says what it is: word, digits (kept as text, so "0042" stays), number, money.
    The whole line has to fit, start to end. Spaces in the template match any run of spaces."""
    from wirewell.runtime.tables import Record
    line = _text(text, "PARTS").strip()
    if len(line) > 5000:
        raise WrongValue("PARTS reads one line at a time, and this text is over 5,000 characters. SPLIT it first.")
    pattern, kinds = _template(_text(template, "PARTS"))
    found = pattern.fullmatch(line)
    if found is None:
        return None
    parts = {}
    for name, kind in kinds.items():
        value = found.group(name).strip()
        if kind == "money":
            value = MONEY(value)
        elif kind == "number":
            plain = value.replace(",", "")
            value = int(plain) if "." not in plain else float(plain)
        parts[name] = value
    return Record("Parts", parts)


FUNCTIONS = {f.__name__: f for f in (SUM, COUNT, AVERAGE, MIN, MAX, ROUND, ROUNDUP, ROUNDDOWN, ABS, IF, AND, OR, NOT,
                                     LEN, UPPER, LOWER, PROPER, TRIM, LEFT, RIGHT, MID, CONCAT, LINES,
                                     FIND, SEARCH, CONTAINS, STARTS_WITH, ENDS_WITH, SUBSTITUTE, SPLIT, JOIN, PARTS,
                                     MONEY, CENTS)}
