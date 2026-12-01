# SPDX-License-Identifier: Apache-2.0
"""The people in the loop: `ask a person to confirm`, `tell the owner`, and `ask the owner`.

`approve(plan)` shows a person this exact plan and waits for their yes. Nothing else counts: not an earlier tap,
not a message from another AI, not a comment in the code. With no person at the keyboard, the answer is no.
"""

from __future__ import annotations

import datetime as dt
import sys

from wirewell.runtime.problems import Declined, NotApproved, Unanswered, WrongValue
from wirewell.runtime.session import APPROVED, current, write_atomic
from wirewell.runtime.values import as_text


def describe(value, indent: str = "  ") -> str:
    """A plan as a person reads it: one line per record or field."""
    from wirewell.runtime.tables import Record
    if isinstance(value, Record):
        return "\n".join(f"{indent}{k}: {'missing' if v is None else as_text(v)}" for k, v in value.fields().items())
    if isinstance(value, dict):
        return "\n".join(f"{indent}{k}: {'missing' if v is None else as_text(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        if not value:
            return f"{indent}(nothing)"
        return "\n".join(f"{indent}{i}. " + describe(v, "").replace("\n", "; ") for i, v in enumerate(value, 1))
    return f"{indent}{as_text(value)}"


class TerminalPerson:
    """A person at the keyboard during `ww run`."""

    def __init__(self, ask=input, out=None, interactive=None):
        self.ask = ask
        self.out = out or sys.stdout
        self.interactive = sys.stdin.isatty() if interactive is None else interactive

    def confirm(self, plan) -> bool:
        print("\nA person needs to confirm this before it goes ahead:\n" + describe(plan) + "\n", file=self.out)
        if not self.interactive:
            print("No one is at the keyboard to confirm, so the answer is no.", file=self.out)
            return False
        if self.ask("Type yes to go ahead: ").strip().lower() == "yes":
            return True
        print("Not approved: the action stops here.", file=self.out)
        return False


class PersonStandIn:
    """`pretend the person approves` / `says no`, in a check."""

    def __init__(self, answer: str):
        if answer not in ("approves", "says yes", "says no", "refuses"):
            raise WrongValue("Say what the person does: pretend the person approves (or: says no).")
        self.answer = answer in ("approves", "says yes")
        self.target = None
        self.shown: list = []

    def confirm(self, plan) -> bool:
        self.shown.append(plan)
        return self.answer


class _People:
    """`person` in a compiled check: `fakes(person=person.fake('approves'))`."""

    @staticmethod
    def fake(answer: str) -> PersonStandIn:
        return PersonStandIn(answer)


person = _People()


def approve(plan) -> None:
    """`ask a person to confirm plan`. A no stops the action here: nothing after it runs."""
    session = current()
    who = session.fakes.get("person") or session.person
    if who is None:
        raise NotApproved("This check reached `ask a person to confirm` without saying what the person does. "
                          "Add `pretend the person approves` (or `says no`).")
    if plan is None:
        raise NotApproved("There's no plan to show the person: it's missing.")
    from wirewell.runtime.effects import snapshot
    shown = snapshot(plan)  # changing the plan after this can't change what was approved
    if not who.confirm(shown):
        raise Declined("The person said no, so the action stopped there.")
    APPROVED.set((APPROVED.get() or ()) + (shown,))


def tell_owner(message) -> None:
    """`tell the owner ...`: printed now, and kept in .ww-data/owner.txt (in memory during a check)."""
    session = current()
    text = as_text(message)
    session.told_owner.append(text)
    if session.in_check:
        return
    print(f"For the owner: {text}")
    log = session.setup.data_dir / "owner.txt"
    before = log.read_text(encoding="utf-8") if log.exists() else ""
    write_atomic(log, before + f"{dt.datetime.now().isoformat(timespec='seconds')}  {text}\n")


def unknown(question: str):
    """`ask the owner "..."`: the program stops here until the owner answers in the code."""
    raise Unanswered(f"The owner hasn't answered: {question}")
