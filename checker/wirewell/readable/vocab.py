# SPDX-License-Identifier: Apache-2.0
"""The readable language's fixed words: sheet keywords, units, what `touches:` words mean, and layer roles."""

from __future__ import annotations

# A sheet starts with one of these (after any notes). A Python-syntax sheet starts with a docstring instead.
SHEET_STARTS = frozenset({"about", "use", "record", "formula", "action", "page", "words", "table", "check", "panel", "let"})

# Words that may follow a number as its unit: `18.5 inches`, `7 pounds per cubic foot`, `60 seconds`.
UNIT_WORDS = frozenset({
    "inch", "inches", "foot", "feet", "yard", "yards", "mile", "miles", "cubic", "square",
    "pound", "pounds", "ounce", "ounces", "ton", "tons", "per",
    "second", "seconds", "minute", "minutes", "hour", "hours", "day", "days", "week", "weeks",
    "dollar", "dollars", "cent", "cents", "percent", "item", "items", "row", "rows",
})

# In a page part, `placeholder 6 rows` means rows=6. Other units stay quantities: `18 pounds` is Quantity(18, 'pounds').
COUNT_WORDS = frozenset({"rows", "columns", "lines"})

SECONDS_PER = {"second": 1, "seconds": 1, "minute": 60, "minutes": 60, "hour": 3600, "hours": 3600}

# `touches:` words for the outside world, and the effects they stand for.
# A table or connector named in `touches:` is looked up in the project instead.
TOUCH_WORDS: dict[str, frozenset[str]] = {
    "internet": frozenset({"Net"}),
    "device storage": frozenset({"Disk", "Write"}),
    "files": frozenset({"Disk", "Write"}),
    "database": frozenset({"Db", "Write"}),
    "bank": frozenset({"MoveMoney", "Net"}),
    "money": frozenset({"MoveMoney", "Net"}),
    "customer email": frozenset({"SendExternal", "Net"}),
    "email": frozenset({"SendExternal", "Net"}),
    "text messages": frozenset({"SendExternal", "Net"}),
    "messages": frozenset({"SendExternal", "Net"}),
    "clock": frozenset({"Clock"}),
    "time": frozenset({"Clock"}),
}
READ_ONLY_DROPS = frozenset({"Write", "MoveMoney", "SendExternal"})  # what `(read)` takes away

# Effects a table's storage uses, by the kind of access.
TABLE_READ = ("Disk",)
TABLE_WRITE = ("Disk", "Write")

# Layer names the readable panel understands, and the checker settings each role sets.
LAYER_ROLES: dict[str, tuple[str, ...]] = {
    "ADAPTER_LAYERS": ("connectors", "tables", "data"),
    "PURE_LAYERS": ("shared", "rules", "domain"),
    "STRICT_LAYERS": ("rules", "actions", "domain", "app"),
    "HELPER_LAYERS": ("shared",),
    "PAGE_LAYERS": ("pages", "ui"),
    "KIT_LAYERS": ("kit",),
}

# Breakers: the dangerous capabilities the panel switches, and the effect each one guards.
# Checked in this order, on whole words ("payroll" is not "pay"); the first match decides.
BREAKER_EFFECTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("write to",), "WriteForeign"),
    (("delete", "deletes", "deleting"), "Destroy"),
    (("money", "pay", "pays", "payment", "payments"), "MoveMoney"),
    (("email", "emails", "message", "messages", "text", "texts", "sms"), "SendExternal"),
)

TRUE_FALSE = {"Yes": "True", "No": "False"}

# Words the language itself uses, so they can't name an input, a value or a field.
RESERVED = frozenset({"Yes", "No", "missing", "blank", "and", "or", "not", "is", "where", "let", "give",
                      "stop", "skip", "if", "otherwise", "for", "each", "in", "try", "expect", "pretend"})

# `if it fails with anything` catches every problem. Allowed to write, so the checker can explain why it's a mistake.
ANYTHING = "anything"
