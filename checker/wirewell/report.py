# SPDX-License-Identifier: Apache-2.0
"""`ww report`: one plain page an owner can read before saying yes to a change.

It says what was inspected, which checks ran and passed, what the app is allowed to do, what reaches the outside
world, and what the owner still has to answer. It's written in Markdown so it can go straight into a pull request,
which then carries its own evidence instead of asking the reader to trust it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wirewell import check
from wirewell.astutil import is_test_function
from wirewell.project import load
from wirewell.readable.messages import EFFECT_WORDS
from wirewell.rules.common import APPROVAL_EFFECTS, REAL_EFFECTS


@dataclass(frozen=True)
class Report:
    text: str
    ready: bool


def build(root: Path) -> Report:
    from wirewell.runtime.run import open_questions, run_checks

    project = load(root)
    name = project.panel.get("PROJECT", root.resolve().name)
    inspection = check.run(root)
    results = run_checks(root) if not inspection.findings else []
    questions = open_questions(root)
    failed = [r for r in results if not r.passed]
    ready = not inspection.findings and bool(results) and not failed and not questions

    out = [f"# WireWell report: {name}", ""]
    if ready:
        out.append("**Ready.** It passed inspection, every check passed, and the owner has no open questions.")
    else:
        why = []
        if inspection.findings:
            why.append(f"inspection found {len(inspection.findings)} problem(s)")
        elif not results:
            why.append("there are no checks")
        if failed:
            why.append(f"{len(failed)} check(s) failed")
        if questions:
            why.append(f"the owner has {len(questions)} open question(s)")
        out.append(f"**Not ready:** {', '.join(why)}.")

    out += ["", "## Inspection", ""]
    if inspection.findings:
        for f in inspection.findings:
            out.append(f"- ✗ {f.label or f.code} `{f.path}:{f.line}`: {f.message}")
    else:
        out.append(f"- ✓ No problems ({inspection.summary}).")

    out += ["", "## Checks", ""]
    if inspection.findings:
        out.append("- Not run: nothing runs until the project passes inspection.")
    elif not results:
        out.append("- ✗ No checks found. Every action needs at least one.")
    for r in results:
        out.append(f"- {'✓' if r.passed else '✗'} {r.name} (`{r.where or r.sheet}`)" + ("" if r.passed else f": {r.message}"))
    if results:
        out += ["", f"{len(results) - len(failed)} of {len(results)} checks passed."]

    out += ["", "## What it may do", "", "Breakers are the owner's switches. Only the owner turns one on.", ""]
    breakers = project.panel.get("BREAKERS")
    if isinstance(breakers, dict) and breakers:
        for breaker, state in breakers.items():
            on = isinstance(state, dict) and state.get("on")
            out.append(f"- **{breaker}: ON** because \"{state.get('because', '')}\"" if on else f"- {breaker}: OFF")
    else:
        out.append("- No breakers, so money, outside messages, deletes and writes to other systems are all OFF.")

    out += ["", "## What reaches the outside world", ""]
    reaching = []
    for info in sorted(project.functions.values(), key=lambda i: (i.module.rel, i.node.lineno)):
        real = info.effects & REAL_EFFECTS
        if not real or info.module.is_test or is_test_function(info.qualname):
            continue
        words = ", ".join(sorted(EFFECT_WORDS.get(e, e) for e in real))
        approval = " · **a person approves first**" if info.effects & APPROVAL_EFFECTS else ""
        reaching.append(f"- `{info.qualname.split('.')[-1]}` in `{info.module.rel}`: {words}{approval}")
    out += reaching or ["- Nothing. Everything stays on this device."]
    addresses = project.panel.get("ADDRESSES")
    if isinstance(addresses, dict) and addresses:
        out += ["", "Addresses the owner set:", ""]
        out += [f"- {connector}: {url}" for connector, url in addresses.items()]

    out += ["", "## Questions for the owner", ""]
    out += [f"- `{rel}:{line}` {q}" for rel, line, q in questions] or ["- None."]
    return Report(text="\n".join(out) + "\n", ready=ready)
