# SPDX-License-Identifier: Apache-2.0
"""Read a readable panel (`panel for "..."`) into the same settings a Python-syntax panel.ww gives the checker."""

from __future__ import annotations

import re

from wirewell.readable.lexer import ReadableError
from wirewell.readable.vocab import LAYER_ROLES


def is_readable_panel(text: str) -> bool:
    return _first_line(text).startswith("panel for ")


def read_panel(text: str) -> dict[str, object]:
    settings: dict[str, object] = {"SYNTAX": "readable"}
    breakers: dict[str, dict[str, object]] = {}
    addresses: dict[str, str] = {}
    for number, line in _lines(text):
        if line.startswith("panel for "):
            settings["PROJECT"] = _quoted(line[len("panel for "):], number, 'panel for "Survey App"')
        elif line.startswith("order:"):
            order = _names(line[len("order:"):])
            if not order:
                raise ReadableError(number, "List the layers in order: order: shared, rules, words, connectors, actions, pages")
            settings["LAYERS"] = {layer: order[:i] for i, layer in enumerate(order)}
            for key, roles in LAYER_ROLES.items():
                settings[key] = [layer for layer in order if layer in roles]
        elif line.startswith("breaker "):
            name, state = _breaker(line, number)
            breakers[name] = state
        elif line.startswith("expect growth in:"):
            settings["GROWTH"] = _names(line[len("expect growth in:"):])
        elif line.startswith("owner:"):
            settings["OWNER"] = line[len("owner:"):].strip().strip('"')
        elif line.startswith("only people change:"):
            settings["OWNERS"] = {"human": _names(line[len("only people change:"):])}
        elif line.startswith("base branch:"):
            settings["BASE_BRANCH"] = line[len("base branch:"):].strip()
        elif line.startswith("address "):
            match = re.fullmatch(r'address\s+([A-Za-z_]\w*)\s+"(https?://[^"\s]+)"\s*', line)
            if not match:
                raise ReadableError(number, 'Write an address as: address office_server "https://office.example.com"')
            addresses[match.group(1)] = match.group(2)
        else:
            raise ReadableError(number, "A panel line starts with: panel for, order:, breaker, expect growth in:, "
                                        "owner:, only people change:, base branch: or address.")
    if "LAYERS" not in settings:
        raise ReadableError(1, "The panel needs an `order:` line listing the layers.")
    settings["BREAKERS"] = breakers
    settings["ADDRESSES"] = addresses
    return settings


def _breaker(line: str, number: int) -> tuple[str, dict[str, object]]:
    match = re.fullmatch(r'breaker\s+(.+?)\s+(ON|OFF)(?:\s+because\s+"([^"]*)")?\s*', line)
    if not match:
        raise ReadableError(number, 'Write a breaker as: breaker move money OFF, or breaker send customer email ON because "why".')
    name, state, reason = match.group(1).strip(), match.group(2), match.group(3)
    if state == "ON" and not reason:
        raise ReadableError(number, f'Breaker `{name}` is ON, so it needs a reason: ON because "..."')
    return name, {"on": state == "ON", "because": reason or ""}


def _lines(text: str):
    for number, raw in enumerate(text.splitlines(), start=1):
        line = _strip_note(raw).strip()
        if line:
            yield number, line


def _strip_note(raw: str) -> str:
    """Drop a `--` note, but not one inside quotes."""
    inside = False
    for i, ch in enumerate(raw):
        if ch == '"':
            inside = not inside
        elif not inside and raw.startswith("--", i):
            return raw[:i]
    return raw


def _first_line(text: str) -> str:
    return next((line for _, line in _lines(text)), "")


def _names(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _quoted(text: str, number: int, example: str) -> str:
    match = re.fullmatch(r'\s*"([^"]*)"\s*', text)
    if not match:
        raise ReadableError(number, f"Put the name in quotes: {example}")
    return match.group(1)
