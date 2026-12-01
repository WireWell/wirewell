# SPDX-License-Identifier: Apache-2.0
"""Breakers: money, outside messages, deletes and writes to other systems stay OFF until the owner switches them on."""

from __future__ import annotations

import re

from wirewell.astutil import is_test_function, iter_functions
from wirewell.findings import Finding
from wirewell.project import Project
from wirewell.readable.vocab import BREAKER_EFFECTS
from wirewell.rules.common import finding

GUARDED = frozenset(effect for _, effect in BREAKER_EFFECTS)


def switched_on(project: Project) -> frozenset[str]:
    """Effects the owner has switched ON, and not also OFF under another breaker name. Shared with the effects rule."""
    return switched_on_panel(project.panel)


def switched_on_panel(panel: dict) -> frozenset[str]:
    """The same, from the panel's values alone (the runtime uses this)."""
    breakers = panel.get("BREAKERS", {})
    if not isinstance(breakers, dict):
        return frozenset()
    states: dict[str, list[bool]] = {}
    for name, state in breakers.items():
        effect = breaker_effect(name)
        if effect and isinstance(state, dict):
            states.setdefault(effect, []).append(bool(state.get("on")))
    return frozenset(effect for effect, ons in states.items() if all(ons))


def breaker_effect(name: str) -> str | None:
    """The capability a breaker guards, from whole words in its name: "write to payroll" is a foreign write, not money."""
    words = re.findall(r"[a-z]+", name.lower())
    spaced = f" {' '.join(words)} "
    for keys, effect in BREAKER_EFFECTS:
        if any((f" {k} " in spaced) if " " in k else (k in words) for k in keys):
            return effect
    return None


def check(project: Project) -> list[Finding]:
    if "BREAKERS" not in project.panel:
        return []  # this project doesn't use breakers
    on = switched_on(project)
    adapters = set(project.setting("ADAPTER_LAYERS"))
    found: list[Finding] = []
    for m in project.source_modules():
        if m.layer in adapters:
            continue  # a connector offering a capability isn't using it; the action that calls it is
        for qual, node in iter_functions(m.tree):
            if is_test_function(qual):
                continue
            off = (project.functions[f"{m.name}.{qual}"].effects & GUARDED) - on
            for effect in sorted(off):
                found.append(finding(m, node, "BREAKER_OFF",
                                     f"`{node.name}()` uses {effect}, but that breaker is OFF in the panel.",
                                     "Ask the owner to switch the breaker ON in panel.ww, with a reason, or remove the code that needs it."))
    return found
