# SPDX-License-Identifier: Apache-2.0
"""Effect vocabulary and the one way a rule builds a finding. Shared by every rule module."""

from __future__ import annotations

import ast

from wirewell.findings import Finding
from wirewell.project import Module

IO_EFFECTS = frozenset({"Net", "Db", "Read"})
WRITE_EFFECTS = frozenset({"Write", "MoveMoney", "SendExternal"})
APPROVAL_EFFECTS = frozenset({"MoveMoney", "SendExternal"})
FORBIDDEN_EFFECTS = frozenset({"WriteForeign", "Destroy"})
PURE_ALLOWED_EFFECTS = frozenset({"Clock"})
REAL_EFFECTS = IO_EFFECTS | WRITE_EFFECTS | FORBIDDEN_EFFECTS | {"Disk"}

PAGE_STATES = ("Loading", "Empty", "Failed", "Ready")


def finding(module: Module, node: ast.AST | None, code: str, message: str, fix: str) -> Finding:
    line = getattr(node, "lineno", 1) if node is not None else 1
    return Finding(code=code, path=module.rel, line=line, message=message, fix=fix)
