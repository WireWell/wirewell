# SPDX-License-Identifier: Apache-2.0
"""Not in WireWell: the escape hatches that would let code get around the other rules.

The rules can only protect what they can see. So a sheet may not reach a function's hidden insides
(`bank.pay.__wrapped__`), import anything outside the project, look things up by name (`getattr`, `eval`),
replace another sheet's functions, swallow an error with `return` inside `finally`, or call the internet
except from a connector that says so.
"""

from __future__ import annotations

import ast

from wirewell.findings import Finding
from wirewell.project import Project
from wirewell.rules.common import finding

# Standard modules a sheet may import: they describe data and can't reach the outside world.
ALLOWED_IMPORTS = frozenset({"__future__", "dataclasses", "typing", "decimal", "enum"})
BLOCKED_CALLS = frozenset({"getattr", "setattr", "delattr", "hasattr", "eval", "exec", "compile", "__import__",
                           "globals", "locals", "vars", "open", "breakpoint", "input", "memoryview", "type",
                           "object", "super"})


def check(project: Project) -> list[Finding]:
    adapters = set(project.setting("ADAPTER_LAYERS"))
    found: list[Finding] = []
    for m in project.modules.values():
        imported = _imported_names(m.tree)
        for node in ast.walk(m.tree):
            problem = _problem(project, node, imported)
            if problem:
                found.append(finding(m, node, "NOT_ALLOWED", *problem))
        found += _http_rules(m, adapters)
    return found


def _problem(project: Project, node: ast.AST, imported: set[str]) -> tuple[str, str] | None:
    if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
        return (f"`{node.attr}` reaches inside a value, around the rules.",
                "Use the value's ordinary fields and functions.")
    if isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
        return (f"`{node.id}` reaches inside the program, around the rules.", "Remove it.")
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
        if isinstance(node, ast.ImportFrom) and node.level:
            return ("Relative imports aren't used in WireWell.", "Import by the sheet's full name, e.g. `from shared.plural import count`.")
        for name in names:
            if name.split(".")[0] not in ALLOWED_IMPORTS and not _in_project(project, name):
                return (f"`{name}` isn't part of this project, so the rules can't see what it does.",
                        "Use a sheet from this project, or ask the owner for a connector.")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
        return (f"`{node.func.id}()` looks things up or runs code the rules can't see.",
                "Call the function or read the field by its name.")
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return ("`global` and `nonlocal` change values from far away.", "Pass the value in and give back the result.")
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
        targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
        for target in targets:
            base = target
            while isinstance(base, (ast.Attribute, ast.Subscript)):
                base = base.value
            if base is not target and isinstance(base, ast.Name) and base.id in imported:
                return (f"This changes `{base.id}`, which belongs to another sheet.",
                        "Change that sheet instead, or give back a new value.")
    if isinstance(node, ast.Try):
        for sub in node.finalbody:
            for inner in ast.walk(sub):
                if isinstance(inner, (ast.Return, ast.Break, ast.Continue)):
                    return ("Leaving from a `finally` block silently throws away any error, including a refusal "
                            "to pay without approval.", "Move the `return`, `break` or `continue` out of `finally`.")
    return None


def _in_project(project: Project, name: str) -> bool:
    """A sheet, or a folder of sheets (`from connectors import office_server`)."""
    return project.resolve_module(name) is not None or any(m.startswith(name + ".") for m in project.modules)


def _imported_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(a.asname or a.name for a in node.names)
    return names


def _http_rules(m, adapters: set[str]) -> list[Finding]:
    """`http` belongs to connectors, and a connector function that uses it says it touches the internet."""
    found: list[Finding] = []
    for node in ast.walk(m.tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = [c for c in ast.walk(node) if isinstance(c, ast.Call) and _is_http(c.func)]
        if not calls:
            continue
        if m.layer not in adapters:
            found.append(finding(m, calls[0], "NOT_ALLOWED", "Only a connector may call the internet directly.",
                                 "Move this into a connector sheet and call that connector instead."))
        elif "Net" not in _declared(node):
            found.append(finding(m, calls[0], "EFFECT_UNDECLARED",
                                 f"`{node.name}()` calls the internet but doesn't say so.",
                                 "Add `@uses(Net)` to it."))
    return found


def _is_http(func: ast.expr) -> bool:
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "http"


def _declared(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    out: set[str] = set()
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "uses":
            out.update(a.id for a in dec.args if isinstance(a, ast.Name))
    return out
