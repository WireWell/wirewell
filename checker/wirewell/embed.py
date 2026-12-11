# SPDX-License-Identifier: Apache-2.0
"""Calling a WireWell project from Python, so an existing program can move over one piece at a time.

    import wirewell

    with wirewell.load("path/to/fees") as fees:
        fee = fees.fee_for(wirewell.CENTS(123456), 275)
        print(fee.cents)

`load` inspects the project first and refuses one with findings or unanswered `ask the owner` questions, exactly as
`ww run` does. Each call runs in the same runtime as `ww run`, so the guardrails still hold: breakers, live-data
rules, `only once`, and approvals. There's no person to ask from Python, so an action that needs one is refused.
"""

from __future__ import annotations

from pathlib import Path

from wirewell import check
from wirewell.findings import to_text
from wirewell.project import ProjectError
from wirewell.runtime.program import Program, RunError
from wirewell.runtime.run import _check_values, _find, device_lock, open_questions


class NotReady(Exception):
    """The project doesn't pass inspection, or the owner still has questions to answer, so it won't load."""


class Project:
    """A loaded project. Its formulas and actions are attributes: `project.fee_for(amount, rate)`."""

    def __init__(self, root: Path, data_dir: Path | None = None):
        self._root = Path(root).resolve()
        self._data_dir = data_dir
        self._program: Program | None = None

    def __enter__(self) -> "Project":
        try:
            result = check.run(self._root)
        except ProjectError as err:
            raise NotReady(f"{err}\n\nNot loading: fix this first.") from None
        if result.findings:
            raise NotReady(to_text(result.findings, result.summary)
                           + "\n\nNot loading: fix these first. Nothing runs until the project passes inspection.")
        questions = open_questions(self._root)
        if questions:
            raise NotReady("Not loading: the owner still needs to answer:\n" + "\n".join(
                f"  {rel}:{line}  {question}" for rel, line, question in questions))
        self._program = Program(self._root, self._data_dir).__enter__()
        return self

    def __exit__(self, *exc) -> None:
        if self._program is not None:
            self._program.__exit__(*exc)
            self._program = None

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        program = self.__dict__.get("_program")
        if program is None:
            raise RunError("Use the project inside `with wirewell.load(...) as project:`.")
        try:
            fn = _find(program, name, want_page=False)
        except RunError as err:
            if "There's no action" in str(err):
                raise AttributeError(f"There's no formula or action called `{name}` in this project.") from None
            raise

        def call(*values):
            _check_values(fn, name, list(values))
            with device_lock(program.setup.data_dir), program.running(in_check=False, who=None):
                return fn(*values)

        call.__name__ = name
        call.__doc__ = fn.__doc__
        return call


def load(root, data_dir=None) -> Project:
    """A project to call from Python. Use it with `with`: the project's sheets load only while it's open."""
    return Project(Path(root), Path(data_dir) if data_dir else None)
