# SPDX-License-Identifier: Apache-2.0
"""Human-owned files: a branch that changes the rules themselves (panel.ww, design, kit) needs a person, not the AI."""

from __future__ import annotations

import fnmatch
import subprocess
from pathlib import Path

from wirewell.findings import Finding
from wirewell.project import PANEL_FILE, Project

DEFAULT_BASE = "main"


def check(project: Project) -> list[Finding]:
    repo = (_git(project.root, "rev-parse", "--show-toplevel") or "").strip()
    if not repo:
        return []  # not under git: nothing to compare against
    owned = _owned_patterns(project)
    return [
        Finding(code="HUMAN_OWNED_CHANGED", path=rel, line=1,
                message=f"This branch changes {rel}, which only a person may change. "
                        "An AI loosening the rules so its own code passes is exactly what this file guards against.",
                fix="Undo the change and fit the code to the rules, or ask a human to make and approve this change (code-owner review).")
        for rel in sorted(_changed_files(project.root, Path(repo), _base(project)))
        if any(fnmatch.fnmatch(rel, pattern) for pattern in owned)
    ]


def _owned_patterns(project: Project) -> list[str]:
    owners = project.panel.get("OWNERS", {})
    human = owners.get("human", []) if isinstance(owners, dict) else []
    return sorted({PANEL_FILE, *human})


def _base(project: Project) -> str:
    value = project.panel.get("BASE_BRANCH", DEFAULT_BASE)
    return value if isinstance(value, str) else DEFAULT_BASE


def _changed_files(root: Path, repo: Path, base: str) -> set[str]:
    """Files changed on this branch since `base`, plus uncommitted changes, relative to the project root."""
    names: set[str] = set()
    committed = _git(root, "diff", "--name-only", f"{base}...HEAD")
    names |= set((committed or "").splitlines())
    for line in (_git(root, "status", "--porcelain") or "").splitlines():
        names.add(line[3:].split(" -> ")[-1])
    prefix = root.resolve().relative_to(repo.resolve()).as_posix()
    prefix = "" if prefix == "." else prefix + "/"
    return {n[len(prefix):] for n in names if n and n.startswith(prefix)}


def _git(cwd: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    # rstrip only: `git status --porcelain` lines start with a meaningful space (" M panel.ww").
    return done.stdout.rstrip("\n") if done.returncode == 0 else None
