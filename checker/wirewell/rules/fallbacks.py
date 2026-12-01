# SPDX-License-Identifier: Apache-2.0
"""No silent fallbacks: business logic may not swallow every error and carry on as if nothing happened."""

from __future__ import annotations

import ast

from wirewell.findings import Finding
from wirewell.project import Project
from wirewell.rules.common import finding

BROAD = frozenset({"Exception", "BaseException"})


def check(project: Project) -> list[Finding]:
    strict = set(project.setting("STRICT_LAYERS"))
    return [
        finding(m, node, "BROAD_EXCEPT",
                "This catches every possible error, so a real failure would be hidden and the code would carry on looking fine.",
                "Catch the specific errors you can handle (e.g. `except (TimedOut, Offline):`) and let the rest fail loudly.")
        for m in project.source_modules()
        if m.layer in strict
        for node in ast.walk(m.tree)
        if isinstance(node, ast.ExceptHandler) and _is_broad(node.type)
    ]


def _is_broad(kind: ast.expr | None) -> bool:
    if kind is None:
        return True
    if isinstance(kind, ast.Name):
        return kind.id in BROAD
    if isinstance(kind, ast.Tuple):
        return any(_is_broad(e) for e in kind.elts)
    return False
