# SPDX-License-Identifier: Apache-2.0
"""Test rules: shared helpers must be tested, and tests may only touch fakes, never live systems."""

from __future__ import annotations

import ast

from wirewell.astutil import call_name, deferred_call_ids, is_test_function, iter_functions
from wirewell.findings import Finding
from wirewell.project import FunctionInfo, Project, referenced_names
from wirewell.rules.common import REAL_EFFECTS, finding


def check(project: Project) -> list[Finding]:
    return _untested_helpers(project) + _sealed_tests(project)


def _test_functions(project: Project):
    for m in project.modules.values():
        for qual, node in iter_functions(m.tree):
            if is_test_function(qual):
                yield m, node


def _untested_helpers(project: Project) -> list[Finding]:
    tested: set[str] = set()
    for _, node in _test_functions(project):
        tested |= referenced_names(node)
    found: list[Finding] = []
    helper_layers = set(project.setting("HELPER_LAYERS"))
    for m in project.source_modules():
        if m.layer not in helper_layers:
            continue
        for qual, node in iter_functions(m.tree):
            public = not qual.split(".")[-1].startswith("_")
            if public and "." not in qual and qual not in tested:
                found.append(finding(m, node, "HELPER_UNTESTED",
                                     f"Shared helper `{qual}()` has no test. Everything in shared/ is used in more than one place, so it must be tested.",
                                     f"Add `def test_{qual}_...():` to {m.rel.removesuffix('.ww')}_test.ww."))
    return found


def _sealed_tests(project: Project) -> list[Finding]:
    found: list[Finding] = []
    memo: dict[str, frozenset[str]] = {}
    for m, node in _test_functions(project):
        for call, faked in _calls_with_stand_ins(node):
            name = call_name(call)
            callee = project.lookup(m, name) if name else None
            if callee is None:
                continue
            real = callee.effects & REAL_EFFECTS
            if not real:
                continue
            if callee.module.layer in project.setting("ADAPTER_LAYERS"):
                reached = frozenset()  # testing a connector itself: it fakes what's beneath it, which we can't name
            else:
                reached = _systems(project, callee, memo, set())
            missing = sorted(reached - faked) if reached else ([] if faked else ["?"])
            if not missing:
                continue
            if not faked:
                message = (f"Test `{node.name}` calls `{name}()`, which uses {', '.join(sorted(real))}, outside `with fakes(...)`. "
                           "A test must never reach a live system (a real $0 AP record was once posted this way).")
            else:
                message = (f"Test `{node.name}` calls `{name}()`, which reaches {', '.join(missing)} with no stand-in. "
                           "A test must never reach a live system (a real $0 AP record was once posted this way).")
            found.append(finding(m, call, "TEST_TOUCHES_REAL", message,
                                 f"Wrap it: `with fakes(...):` passing a fake for every system `{name}()` touches"
                                 + (f" (missing: {', '.join(m_ for m_ in missing if m_ != '?')})." if faked else ".")))
    return found


def _calls_with_stand_ins(func: ast.FunctionDef | ast.AsyncFunctionDef):
    """Every call in a test, with the names of the systems the surrounding `with fakes(...)` blocks stand in for."""

    def visit(node: ast.AST, faked: frozenset[str]):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            inner = faked
            for item in node.items:
                expr = item.context_expr
                if isinstance(expr, ast.Call) and (call_name(expr) or "").rsplit(".", 1)[-1] == "fakes":
                    inner = inner | {k.arg for k in expr.keywords if k.arg}
                yield from visit(expr, faked)
            for stmt in node.body:
                yield from visit(stmt, inner)
            return
        if isinstance(node, ast.Call):
            yield node, faked
        for child in ast.iter_child_nodes(node):
            yield from visit(child, faked)

    yield from visit(func, frozenset())


def _systems(project: Project, info: FunctionInfo, memo: dict[str, frozenset[str]], visiting: set[str]) -> frozenset[str]:
    """The outside systems a function reaches: each adapter it ends up calling, named as tests name their stand-ins."""
    if info.qualname in memo:
        return memo[info.qualname]
    if info.module.layer in project.setting("ADAPTER_LAYERS"):
        qual = info.qualname[len(info.module.name) + 1:]
        system = qual.split(".")[0] if "." in qual else info.module.name.rsplit(".", 1)[-1]
        memo[info.qualname] = frozenset({system})
        return memo[info.qualname]
    if info.qualname in visiting:
        return frozenset()
    visiting.add(info.qualname)
    deferred = deferred_call_ids(info.node)
    reached: set[str] = set()
    for call in ast.walk(info.node):
        if isinstance(call, ast.Call) and id(call) not in deferred and (name := call_name(call)):
            callee = project.lookup(info.module, name)
            if callee is not None:
                reached |= _systems(project, callee, memo, visiting)
    visiting.discard(info.qualname)
    memo[info.qualname] = frozenset(reached)
    return memo[info.qualname]
