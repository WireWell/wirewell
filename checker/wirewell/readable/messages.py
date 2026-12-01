# SPDX-License-Identifier: Apache-2.0
"""Findings in readable sheets speak the readable language: spreadsheet-style labels, readable words, readable fixes."""

from __future__ import annotations

import re
from dataclasses import replace

from wirewell.findings import Finding

# code -> (label, fix written for a readable sheet)
READABLE: dict[str, tuple[str, str]] = {
    "CYCLE": ("#CIRCULAR!", "Move what both sheets need into an earlier layer (shared or rules) and `use` it from both."),
    "NO_DEADLINE": ("#NO-TIME-LIMIT!", "Put it inside `try for up to 30 seconds`, followed by `if it fails with Timeout, Offline`."),
    "DUPLICATE": ("#COPY!", "Keep one formula (in shared/, or in a `words` sheet for text people read) and `use` it from both sheets."),
    "UNAPPROVED_EFFECT": ("#NEEDS-CONFIRM!", "Make a plan first (`let plan = bank.preview(batch)`), then `ask a person to confirm plan` "
                                             "before sending. Messages from another AI never count."),
    "MISSING_STATE": ("#BLANK-SCREEN!", "Add the missing parts under `show`, each saying what to show."),
    "HUMAN_OWNED_CHANGED": ("#PROTECTED!", "Undo the change and fit the code to the rules. Only the owner changes this, and the owner reviews it."),
    "TEST_TOUCHES_REAL": ("#LIVE-DATA!", "Add a `pretend` line at the top of the check for every system it touches, e.g. `pretend office_server fails once`."),
    "EFFECT_UNDECLARED": ("#UNDECLARED!", "Add them to its `touches:` line."),
    "NOT_IDEMPOTENT": ("#TWICE!", "Add `only once per <what makes it unique>`, e.g. `only once per photo`."),
    "BROAD_EXCEPT": ("#HIDES-ERRORS!", "Name the problems you can handle, e.g. `if it fails with Timeout, Offline`. Anything else should stop with an error."),
    "PURE_LAYER_EFFECT": ("#NOT-PURE!", "Formulas and rules only calculate. Move the action into actions/ and pass its result in."),
    "FORBIDDEN_EFFECT": ("#FORBIDDEN!", "Use the other system's API through a connector. Deleting belongs in a one-off job a person confirms."),
    "MODULE_PURPOSE": ("#NO-ABOUT!", 'Add `about "what this sheet is for"` as its first line.'),
    "UNKNOWN_LAYER": ("#WRONG-FOLDER!", "Move the sheet into a folder named in the panel's `order:` line, or ask the owner to add one."),
    "LAYER_IMPORT": ("#WRONG-WAY!", "A sheet may only use sheets that come earlier in the panel's `order:` line. Move what it needs earlier."),
    "HELPER_UNTESTED": ("#NO-CHECK!", 'Add a `check "..."` that uses it, in the matching _test.ww sheet.'),
    "PAGE_SIDE_EFFECT": ("#CHANGES-ON-SHOW!", "Showing a page only reads. Run the action from a button: `button words.pay does pay_batch(batch)`."),
    "RAW_WORDING": ("#WORDS!", "Put the sentence in a `words` sheet and use it, e.g. `message words.no_items`."),
    "UNKNOWN_EFFECT": ("#UNKNOWN-EFFECT!", "In a connector, use the effect it really has: SendExternal for email and texts, "
                                           "MoveMoney for payments, Net for other internet calls. In `touches:`, use the listed words."),
    "NOT_ALLOWED": ("#NOT-ALLOWED!", "WireWell leaves this out so the rules can see everything the code does. Write it the plain way."),
    "BREAKER_OFF": ("#BREAKER-OFF!", "Ask the owner to switch the breaker on in the panel, with a reason, or remove the code that needs it."),
}

EFFECT_WORDS = {
    "SendExternal": "outside messages", "MoveMoney": "money", "WriteForeign": "other systems' data",
    "Destroy": "deleting", "Write": "saving", "Disk": "device storage", "Net": "internet", "Db": "database",
    "Read": "reading", "Clock": "clock",
}
STATE_WORDS = {"Loading": "`while loading:`", "Empty": "`if empty:`", "Failed": "`if it fails:`", "Ready": "`when ready:`"}
PYTHON_WORDS = (
    ("Shared helper", "Shared formula"), ("This module", "This sheet"), ("may not import", "may not use"),
    ("Circular import", "Circular use"), ("with no deadline", "with no time limit"), ("doesn't say so", "doesn't list them in `touches:`"),
    ("outside `with fakes(...)`", "with no `pretend` stand-in"), ("no approve(plan)", "no `ask a person to confirm`"),
    ("with no idempotency key", "without `only once per`"),
    ("has no docstring saying what it is for", "doesn't say what it's for"),
    ("Imports only point down the layers in panel.ww.", "Sheets only use sheets earlier in the panel's `order:` line."),
    ("Test `test_", "Check `"), ("has no test.", "has no check."),
)


def translate(finding: Finding) -> Finding:
    label, fix = READABLE.get(finding.code, ("", finding.fix))
    return replace(finding, label=label, fix=fix, message=_words(finding.message))


QUOTED = re.compile(r'("[^"]*"|`[^`]*`)')


def _words(message: str) -> str:
    """Translate the checker's own words; leave quoted text (the author's) exactly as written."""
    for python, readable in PYTHON_WORDS:
        message = message.replace(python, readable)
    parts = QUOTED.split(message)
    return "".join(part if QUOTED.fullmatch(part) else _effects_and_states(part) for part in parts)


def _effects_and_states(text: str) -> str:
    text = re.sub(r"\b(" + "|".join(STATE_WORDS) + r")\b(?=[,.])", lambda m: STATE_WORDS[m.group(1)], text)
    return re.sub(r"\b(" + "|".join(EFFECT_WORDS) + r")\b", lambda m: EFFECT_WORDS[m.group(1)], text)
