# SPDX-License-Identifier: Apache-2.0
"""The runtime's commands. `ww run` and `ww show` refuse to start until the project passes inspection and every
`ask the owner` question is answered: nothing goes live with a known problem or a guess in it."""

from __future__ import annotations

import sys

from wirewell import check
from wirewell.findings import to_text
from wirewell.project import ProjectError
from wirewell.runtime.pages import draw
from wirewell.runtime.person import TerminalPerson
from wirewell.runtime.problems import Guardrail, Problem
from wirewell.runtime.program import RunError
from wirewell.runtime.run import explain, location, open_questions, parse_value, run_action, run_checks, show_page


def main(args) -> int:
    try:
        if args.command == "test":
            return _test(args)
        return _run(args)
    except (RunError, ProjectError) as err:
        print(f"✗ {err}", file=sys.stderr)
        return 2


def _test(args) -> int:
    results = run_checks(args.project)
    for r in results:
        mark = "✓" if r.passed else "✗"
        print(f"{mark} {r.name}  ({r.where or r.sheet})")
        if not r.passed:
            print(f"    {r.message}")
    failed = sum(not r.passed for r in results)
    print(f"\n{len(results) - failed} of {len(results)} checks passed." if results else "No checks found.")
    return 1 if failed else 0


def _ready(root) -> bool:
    result = check.run(root)
    if result.findings:
        print(to_text(result.findings, result.summary))
        print("\nNot running: fix these first. Nothing runs until the project passes inspection.")
        return False
    questions = open_questions(root)
    if questions:
        print("Not running: the owner still needs to answer:")
        for rel, line, question in questions:
            print(f"  {rel}:{line}  {question}")
        return False
    return True


def _run(args) -> int:
    root = args.project.resolve()
    if not _ready(root):
        return 1
    values = [parse_value(v) for v in args.values]
    person = TerminalPerson()
    try:
        if args.command == "show":
            for line in show_page(root, args.page, values, person, state=args.state, tap=args.tap):
                print(line)
            return 0
        result = run_action(root, args.action, values, person)
    except (Problem, Guardrail, Exception) as err:  # noqa: BLE001 - say what stopped it, in words
        if isinstance(err, (RunError, ProjectError)):
            raise
        where = location(err, root)
        print(f"✗ {explain(err)}" + (f"  ({where})" if where else ""), file=sys.stderr)
        return 1
    if result is not None:
        print("\n".join(draw(result)))
    print("Done.")
    return 0
