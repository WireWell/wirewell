# SPDX-License-Identifier: Apache-2.0
"""Tables: typed records kept on the device, `where` conditions, and the stand-ins checks use instead.

A compiled `table` is a class that only declares FIELDS, SYNC and DEFAULTS. The loader swaps it for a Table,
which keeps the records: in a JSON file under .ww-data/tables/ for a live run, in memory for a check.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
from decimal import Decimal
from pathlib import Path

from wirewell.runtime.problems import LiveData, WrongValue
from wirewell.runtime.session import current, write_atomic
from wirewell.runtime.values import Money, Quantity, as_text

# ---------------------------------------------------------------- conditions

class Condition:
    """A test on one record, built once (`row_.sent == False`) and tried on each record."""

    def __init__(self, test, text: str):
        self.test, self.text = test, text

    def __call__(self, record) -> bool:
        return bool(self.test(record))

    def __and__(self, other):
        other = _as_condition(other)
        return Condition(lambda r: self(r) and other(r), f"{self.text} and {other.text}")

    def __or__(self, other):
        other = _as_condition(other)
        return Condition(lambda r: self(r) or other(r), f"{self.text} or {other.text}")

    def __invert__(self):
        return Condition(lambda r: not self(r), f"not {self.text}")

    def __bool__(self):
        raise WrongValue("A record condition was used as Yes/No. Use it after `where`.")

    def __repr__(self):
        return f"where {self.text}"


def _as_condition(value) -> Condition:
    if isinstance(value, Condition):
        return value
    return Condition(lambda r, v=bool(value): v, as_text(bool(value)))


class Field:
    """`row_.sent`: a field of whichever record is being tested."""

    def __init__(self, name: str):
        self.name = name

    def _compare(self, op: str, value, test):
        shown = "missing" if value is None else repr(value)
        return Condition(lambda r: test(r.value_of(self.name), value), f"{self.name} {op} {shown}")

    def __eq__(self, value):  # type: ignore[override]
        return self._compare("=", value, lambda a, b: a is None if b is None else a == b)

    def __ne__(self, value):  # type: ignore[override]
        return self._compare("<>", value, lambda a, b: a is not None if b is None else a != b)

    def __lt__(self, value):
        return self._compare("<", value, lambda a, b: a is not None and a < b)

    def __le__(self, value):
        return self._compare("<=", value, lambda a, b: a is not None and a <= b)

    def __gt__(self, value):
        return self._compare(">", value, lambda a, b: a is not None and a > b)

    def __ge__(self, value):
        return self._compare(">=", value, lambda a, b: a is not None and a >= b)

    __hash__ = None  # type: ignore[assignment]


class _Row:
    def __getattr__(self, name: str) -> Field:
        if name.startswith("__"):
            raise AttributeError(name)
        return Field(name)


row_ = _Row()

# ---------------------------------------------------------------- records

class Record:
    """One record. Read its fields like `photo.room`. A record never changes; `update` saves a new version."""

    __slots__ = ("_table", "_values")

    def __init__(self, table: str, values: dict):
        object.__setattr__(self, "_table", table)
        object.__setattr__(self, "_values", dict(values))

    def value_of(self, name: str):
        if name not in self._values:
            raise WrongValue(f"{self._table} has no field called `{name}`. Its fields: {', '.join(self._values)}.")
        return self._values[name]

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return self.value_of(name)

    def __setattr__(self, name, value):
        raise WrongValue(f"A record can't be changed directly. Use `update {self._table} set {name} = ... where ...`.")

    def __eq__(self, other):
        return isinstance(other, Record) and other._table == self._table and other._values == self._values

    def __hash__(self):
        return hash((self._table, self._values.get("id")))

    def __reduce__(self):  # copying a record (to snapshot an approved plan) makes a new one, never edits this one
        return (Record, (self._table, self._values))

    def __deepcopy__(self, memo):
        import copy
        return Record(self._table, copy.deepcopy(self._values, memo))

    def __ww_identity__(self) -> str:
        if self._values.get("id") is None:
            raise WrongValue(f"`only once per` needs to tell {self._table} records apart, but they have no id. "
                             "Add `id: AutoNumber` to the table, or use a field that names each record.")
        return f"{self._table}#{self._values['id']}"

    def fields(self) -> dict:
        return dict(self._values)

    def __repr__(self):
        shown = ", ".join(f"{k}: {_word(v)}" for k, v in self._values.items())
        return f"{self._table}({shown})"


def _word(value) -> str:
    return "missing" if value is None else "blank" if value == "" else as_text(value)


# ---------------------------------------------------------------- types

_YES_NO = {"Yes/No", "Yes or No", "Boolean"}
_MONEY = {"Money", "Currency"}


def _check_value(table: str, name: str, kind: str, value, tables: set[str]):
    """The value as stored, or a WrongValue saying what this field takes."""
    if value is None:
        return None
    if isinstance(value, Record):  # a link to another table's record: keep its id
        return value.value_of("id")

    def wrong(what: str):
        return WrongValue(f"{table}.{name} takes {what}, not {as_text(value)!r}.")

    if kind == "AutoNumber":
        raise WrongValue(f"{table}.{name} is numbered automatically and can't be set.")
    if kind == "Number" or kind in tables:
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Quantity)):
            raise wrong("a number")
    elif kind in _MONEY:
        if isinstance(value, bool) or not isinstance(value, (Money, int, float, Decimal)):
            raise wrong("an amount of money")
        try:
            amount = Money(value)
        except WrongValue as err:
            raise WrongValue(f"{table}.{name} takes an exact amount of money: {err.message}") from None
        if not amount.whole_cents():
            shown = repr(value) if isinstance(value, float) else f"{amount.amount.normalize():f}"
            raise WrongValue(f"{table}.{name} takes a whole number of cents, not {shown}. Round it first, and say "
                             'how: ROUND(amount, 2, "halves to even").')
        return amount
    elif kind == "Text":
        if not isinstance(value, str):
            raise wrong("text")
    elif kind in _YES_NO:
        if not isinstance(value, bool):
            raise wrong("Yes or No")
    elif kind in ("Date and Time", "Date"):
        if isinstance(value, str):
            try:
                value = dt.datetime.fromisoformat(value)
            except ValueError as err:
                raise wrong("a date") from err
        if not isinstance(value, dt.date):
            raise wrong("a date")
        return value.date() if kind == "Date" and isinstance(value, dt.datetime) else value
    return value


def _to_json(value):
    if isinstance(value, (dt.date, dt.datetime)):
        return {"date": value.isoformat()}
    if isinstance(value, Money):
        return {"money": value.stored()}
    if isinstance(value, Decimal):
        return {"exact": str(value)}
    if isinstance(value, Quantity):
        return {"amount": value.value, "unit": dict(value.unit)}
    return value


def _from_json(value):
    if isinstance(value, dict):
        if "date" in value:
            text = value["date"]
            return dt.datetime.fromisoformat(text) if "T" in text else dt.date.fromisoformat(text)
        if "money" in value:
            return Money(Decimal(value["money"]))
        if "exact" in value:
            return Decimal(value["exact"])
        if "amount" in value:
            return Quantity(value["amount"], value["unit"])
    return value


# ---------------------------------------------------------------- storage

class MemoryStore:
    def __init__(self, rows: list[dict] | None = None):
        self.rows = [dict(r) for r in rows or []]
        self.next_id = max([r.get("id") or 0 for r in self.rows] + [0]) + 1
        self.lock = threading.RLock()

    def load(self) -> list[dict]:
        return self.rows

    def save(self) -> None:
        pass


class FileStore(MemoryStore):
    """A table's records on the device: one JSON file, replaced whole on each save so it's never half-written."""

    def __init__(self, path: Path):
        self.path = path
        rows = []
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = [{k: _from_json(v) for k, v in r.items()} for r in data.get("rows", [])]
        super().__init__(rows)
        if path.exists():
            self.next_id = max(self.next_id, json.loads(path.read_text(encoding="utf-8")).get("next_id", 1))

    def save(self) -> None:
        rows = [{k: _to_json(v) for k, v in r.items()} for r in self.rows]
        write_atomic(self.path, json.dumps({"next_id": self.next_id, "rows": rows}, indent=1, sort_keys=True))


class Table:
    """What `table Photos` becomes when the program runs."""

    def __init__(self, name: str, fields: dict, sync: dict, defaults: dict, module: str):
        self.name, self.fields, self.sync, self.defaults, self.module = name, dict(fields), dict(sync), dict(defaults), module
        self._live: FileStore | None = None
        self._live_lock = threading.Lock()

    def __repr__(self):
        return f"table {self.name}"

    # which records: a stand-in during a check, the device otherwise
    def _store(self) -> MemoryStore:
        session = current()
        stand_in = session.fakes.get(id(self))
        if stand_in is not None:
            return stand_in.store
        if session.in_check:
            raise LiveData(f"This check reached the real {self.name} table. Add `pretend {self.name} has ...` "
                           f"(or `pretend {self.name} is empty`).")
        with self._live_lock:
            if self._live is None or self._live.path.parent != session.setup.data_dir / "tables":
                self._live = FileStore(session.setup.data_dir / "tables" / f"{self.name}.json")
            return self._live

    def _known_tables(self) -> set[str]:
        return {k for k in self.fields.values() if k[:1].isupper() and k not in ("AutoNumber", "Number", "Text", "Money", "Currency",
                                                                               "Date", "Date and Time") and k not in _YES_NO}

    def _record(self, row: dict) -> Record:
        values = {name: row.get(name) for name in self.fields}
        for name, kind in self.fields.items():  # money saved before it had its own kind comes back as money
            if kind in _MONEY and isinstance(values[name], Decimal):
                values[name] = Money(values[name])
        return Record(self.name, values)

    def _checked(self, values: dict, adding: bool) -> dict:
        tables = self._known_tables()
        out = {}
        for name, value in values.items():
            if name not in self.fields:
                raise WrongValue(f"{self.name} has no field called `{name}`. Its fields: {', '.join(self.fields)}.")
            out[name] = _check_value(self.name, name, self.fields[name], value, tables)
        return out

    def __ww_records__(self) -> list:
        """Every record: `COUNT(Payments)`, `for each p in Payments`."""
        return self.where(True)

    def __iter__(self):
        return iter(self.__ww_records__())

    def get(self, key):
        """The record with this id, or missing."""
        key = key.value_of("id") if isinstance(key, Record) else key
        store = self._store()
        with store.lock:
            for row in store.load():
                if row.get("id") == key:
                    return self._record(row)
        return None

    def where(self, condition):
        """Every record that matches, as a list (worked out now, so later changes don't move it)."""
        condition = _as_condition(condition)
        store = self._store()
        with store.lock:
            return [r for r in (self._record(row) for row in store.load()) if condition(r)]

    def add(self, **values):
        checked = self._checked(values, adding=True)
        store = self._store()
        with store.lock:
            row = {name: self.defaults.get(name) for name in self.fields}
            row.update(checked)
            for name, kind in self.fields.items():
                if kind == "AutoNumber":
                    row[name] = store.next_id
            store.next_id += 1
            store.load().append(row)
            store.save()
            return self._record(row)

    def update(self, where, **values):
        """Change every matching record. Gives back how many changed."""
        condition = _as_condition(where)
        checked = self._checked(values, adding=False)
        store = self._store()
        with store.lock:
            changed = 0
            for row in store.load():
                if condition(self._record(row)):
                    row.update(checked)
                    changed += 1
            if changed:
                store.save()
            return changed

    def merge(self, mine: Record | None, theirs: dict) -> dict:
        """One record's fields after syncing in `theirs`, following each field's sync rule (`keep unless blank`, ...)."""
        current_values = mine.fields() if mine is not None else {}
        result = dict(current_values)
        for name, incoming in theirs.items():
            rule = self.sync.get(name, "newest wins")
            if rule == "keep unless blank" and incoming == "":
                continue
            if rule == "keep unless missing" and incoming is None:
                continue
            if rule == "replace, but never with nothing" and incoming in (None, ""):
                continue
            result[name] = incoming
        return result

    def fake(self, description: str = "") -> "TableStandIn":
        """`pretend Photos has 2 unsent photos for survey 7` -> Photos.fake("has 2 unsent photos for survey 7")."""
        return TableStandIn(self, description)


# ---------------------------------------------------------------- stand-ins for checks

_NUMBERS = {"no": 0, "zero": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
            "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "twenty": 20}
_TOKEN = re.compile(r'"(?:[^"]|"")*"|-?\d+(?:\.\d+)?|[A-Za-z_][\w/]*|;|,')


class TableStandIn:
    """Records a check pretends a table has. Only plain phrases are understood; anything else is a clear error."""

    HELP = ('Write it like: `pretend Photos has 2 unsent photos for survey 7`, `pretend Photos has 1 photo with '
            'room "Hall"`, or `pretend Photos is empty`.')

    def __init__(self, table: Table, description: str):
        self.table = table
        self.target = table
        self.store = MemoryStore()
        for clause in [c.strip() for c in description.split(";") if c.strip()]:
            for values in self._clause(clause):
                with_defaults = {n: table.defaults.get(n) for n in table.fields}
                with_defaults.update(table._checked(values, adding=True))
                for name, kind in table.fields.items():
                    if kind == "AutoNumber":
                        with_defaults[name] = self.store.next_id
                self.store.next_id += 1
                self.store.rows.append(with_defaults)

    def _fail(self, clause: str, why: str):
        raise WrongValue(f"`pretend {self.table.name} {clause}`: {why} {self.HELP}")

    def _clause(self, clause: str) -> list[dict]:
        words = _TOKEN.findall(clause)
        if words in (["is", "empty"], ["has", "nothing"]):
            return []
        if len(words) < 3 or words[0] != "has":
            self._fail(clause, "WireWell didn't understand this.")
        count_word = words[1].lower()
        if count_word.isdigit():
            count = int(count_word)
        elif count_word in _NUMBERS:
            count = _NUMBERS[count_word]
        else:
            self._fail(clause, f"`{words[1]}` isn't a count.")
        rest = words[2:]
        noun_at = next((i for i, w in enumerate(rest) if self._is_noun(w)), None)
        if noun_at is None:
            self._fail(clause, f"Say what it has: {self.table.name.lower()} (or records).")
        values: dict = {}
        for adjective in rest[:noun_at]:
            values.update(self._adjective(clause, adjective))
        tail = rest[noun_at + 1:]
        if tail:
            if tail[0] not in ("for", "with", "where"):
                self._fail(clause, f"After `{rest[noun_at]}`, use `for` or `with`, e.g. `for survey 7`.")
            values.update(self._pairs(clause, tail[1:]))
        return [dict(values) for _ in range(count)]

    def _is_noun(self, word: str) -> bool:
        w = word.lower()
        name = self.table.name.lower()
        return w in (name, name.rstrip("s"), name + "s", "record", "records", "row", "rows")

    def _yes_no_fields(self) -> set[str]:
        return {n for n, k in self.table.fields.items() if k in _YES_NO}

    def _adjective(self, clause: str, word: str) -> dict:
        flags = self._yes_no_fields()
        if word in flags:
            return {word: True}
        if word.startswith("un") and word[2:] in flags:
            return {word[2:]: False}
        if word.startswith("not_") and word[4:] in flags:
            return {word[4:]: False}
        self._fail(clause, f"WireWell doesn't know what `{word}` means for {self.table.name}. Use a Yes/No field "
                           f"({', '.join(sorted(flags)) or 'it has none'}), with `un` in front for No.")

    def _pairs(self, clause: str, words: list[str]) -> dict:
        values: dict = {}
        i = 0
        while i < len(words):
            name = words[i]
            if name not in self.table.fields:
                self._fail(clause, f"{self.table.name} has no field called `{name}`.")
            if i + 1 >= len(words):
                self._fail(clause, f"Give `{name}` a value.")
            values[name] = _literal(words[i + 1])
            i += 2
            if i < len(words) and words[i] in ("and", ","):
                i += 1
        return values


def _literal(word: str):
    if word.startswith('"'):
        return word[1:-1].replace('""', '"')
    if word in ("Yes", "No"):
        return word == "Yes"
    if word == "missing":
        return None
    if word == "blank":
        return ""
    try:
        return int(word)
    except ValueError:
        try:
            return float(word)
        except ValueError:
            return word
