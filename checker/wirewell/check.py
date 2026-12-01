# SPDX-License-Identifier: Apache-2.0
"""Run every rule over a project, and refuse to report success when nothing was checked."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wirewell.astutil import is_test_function
from wirewell.findings import Finding
from wirewell.project import PANEL_FILE, Project, load
from wirewell.readable.messages import translate
from wirewell.rules import ALL


@dataclass(frozen=True)
class Result:
    findings: list[Finding]
    summary: str


def run(root: Path) -> Result:
    project = load(root)
    findings = [f for rule in ALL for f in rule.check(project)]
    findings += _covered_nothing(project)
    findings = [translate(f) if _readable(project, f.path) else f for f in findings]
    return Result(findings=sorted(findings, key=lambda f: (f.path, f.line, f.code)), summary=_summary(project))


def _readable(project: Project, rel: str) -> bool:
    """Was this finding's file written in readable syntax? Then its finding is shown in readable words."""
    if rel == PANEL_FILE:
        return project.panel.get("SYNTAX") == "readable"
    return any(m.rel == rel and m.syntax == "readable" for m in project.modules.values())


def _covered_nothing(project: Project) -> list[Finding]:
    if project.source_modules():
        return []
    return [Finding(code="COVERED_NOTHING", path=".", line=1,
                    message="No .ww source files were found, so nothing was checked. A check that checks nothing must not pass.",
                    fix="Run `ww check` from the project root, or check that source files end in .ww.")]


def _summary(project: Project) -> str:
    functions = [q for q in project.functions if not is_test_function(q)]
    tests = [q for q in project.functions if is_test_function(q)]
    return f"checked {len(project.source_modules())} modules, {len(functions)} functions, {len(tests)} tests"
