# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for reading Python-syntax trees. Every rule reads code through these, never its own copy."""

from __future__ import annotations

import ast
from collections.abc import Iterator


def dotted_name(node: ast.AST) -> str | None:
    """`a.b.c` for a Name/Attribute chain, else None (calls on call results, subscripts, ...)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def call_name(call: ast.Call) -> str | None:
    return dotted_name(call.func)


def decorator_name(dec: ast.expr) -> str | None:
    target = dec.func if isinstance(dec, ast.Call) else dec
    name = dotted_name(target)
    return name.rsplit(".", 1)[-1] if name else None


def decorator_arg_names(dec: ast.expr) -> list[str]:
    """Positional Name arguments of a decorator call: `@uses(Net, Disk)` -> ["Net", "Disk"]."""
    if not isinstance(dec, ast.Call):
        return []
    return [a.id for a in dec.args if isinstance(a, ast.Name)]


def decorators(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.expr]:
    found: dict[str, ast.expr] = {}
    for dec in func.decorator_list:
        name = decorator_name(dec)
        if name:
            found[name] = dec
    return found


def declared_effects(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    dec = decorators(func).get("uses")
    return set(decorator_arg_names(dec)) if dec is not None else set()


def iter_functions(tree: ast.Module) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Top-level functions as `name`, methods as `Class.name`."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f"{node.name}.{item.name}", item


def calls_with_guard(root: ast.AST, guards: set[str]) -> Iterator[tuple[ast.Call, bool]]:
    """Every call under `root`, and whether it sits inside `with <guard>(...)` for a guard name."""

    def visit(node: ast.AST, guarded: bool) -> Iterator[tuple[ast.Call, bool]]:
        if isinstance(node, (ast.With, ast.AsyncWith)):
            opens_guard = any(_is_guard(item.context_expr, guards) for item in node.items)
            for item in node.items:
                yield from visit(item.context_expr, guarded)
            for stmt in node.body:
                yield from visit(stmt, guarded or opens_guard)
            return
        if isinstance(node, ast.Call):
            yield node, guarded
        for child in ast.iter_child_nodes(node):
            yield from visit(child, guarded)

    yield from visit(root, False)


def _is_guard(expr: ast.expr, guards: set[str]) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    name = call_name(expr)
    return bool(name) and name.rsplit(".", 1)[-1] in guards


def deferred_call_ids(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[int]:
    """Calls inside nested functions and lambdas: they run later (e.g. when a button is tapped), not now."""
    ids: set[int] = set()
    for node in ast.walk(func):
        if node is not func and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            ids |= {id(c) for c in ast.walk(node) if isinstance(c, ast.Call)}
    return ids


def body_without_docstring(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    body = func.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        if isinstance(body[0].value.value, str):
            return body[1:]
    return body


def is_test_function(name: str) -> bool:
    return name.rsplit(".", 1)[-1].startswith("test_")
