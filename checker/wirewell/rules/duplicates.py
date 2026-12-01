# SPDX-License-Identifier: Apache-2.0
"""Shared helpers are required: two functions with the same logic under different names is an error."""

from __future__ import annotations

import ast
import copy
import hashlib

from wirewell.astutil import body_without_docstring, iter_functions
from wirewell.findings import Finding
from wirewell.project import Project
from wirewell.rules.common import finding

MIN_NODES = 15  # below this, sameness is coincidence (a one-line getter), not duplication


def check(project: Project) -> list[Finding]:
    first_seen: dict[str, tuple[str, str, int]] = {}
    found: list[Finding] = []
    for m in project.source_modules():
        for qual, node in iter_functions(m.tree):
            fingerprint = _fingerprint(node)
            if fingerprint is None:
                continue
            if fingerprint not in first_seen:
                first_seen[fingerprint] = (m.rel, qual, node.lineno)
                continue
            rel, other, line = first_seen[fingerprint]
            found.append(finding(m, node, "DUPLICATE",
                                 f"`{qual}()` has the same logic as `{other}()` at {rel}:{line}.",
                                 "Keep one: move it to shared/ (or wording/ if it is user-facing text) and import it from both places."))
    return found


def _fingerprint(func: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    body = body_without_docstring(func)
    if sum(1 for stmt in body for _ in ast.walk(stmt)) < MIN_NODES:
        return None
    shape = ast.Module(body=[_alpha_rename(func.args, body)], type_ignores=[])
    return hashlib.sha256(ast.dump(shape).encode()).hexdigest()


def _alpha_rename(args: ast.arguments, body: list[ast.stmt]) -> ast.stmt:
    """Rename parameters and local variables to v0, v1, ... so naming can't hide a copy.

    Names the function doesn't bind itself (calls like `len`, imported helpers) keep their
    names: `len(x)` and `max(x)` are different logic.
    """
    wrapper = ast.FunctionDef(name="f", args=copy.deepcopy(args), body=copy.deepcopy(body),
                              decorator_list=[], returns=None, type_params=[])
    local = {n.arg for n in ast.walk(wrapper) if isinstance(n, ast.arg)}
    local |= {n.id for n in ast.walk(wrapper) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    names: dict[str, str] = {}

    def rename(name: str) -> str:
        return names.setdefault(name, f"v{len(names)}") if name in local else name

    for node in ast.walk(wrapper):
        if isinstance(node, ast.arg):
            node.arg = rename(node.arg)
            node.annotation = None
        elif isinstance(node, ast.Name):
            node.id = rename(node.id)
    return wrapper
