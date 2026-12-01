# SPDX-License-Identifier: Apache-2.0
"""Effect rules: I/O has deadlines, effects are declared, pure layers stay pure, and money or messages need idempotency and a human."""

from __future__ import annotations

import ast

from wirewell.astutil import call_name, calls_with_guard, deferred_call_ids, is_test_function, iter_functions
from wirewell.findings import Finding
from wirewell.project import FunctionInfo, Module, Project
from wirewell.rules.breakers import switched_on
from wirewell.rules.common import (
    APPROVAL_EFFECTS,
    FORBIDDEN_EFFECTS,
    IO_EFFECTS,
    PURE_ALLOWED_EFFECTS,
    WRITE_EFFECTS,
    finding,
)

ONEOFF_PREFIX = "scripts/oneoff/"


def check(project: Project) -> list[Finding]:
    found: list[Finding] = []
    for m in project.source_modules():
        for qual, node in iter_functions(m.tree):
            if is_test_function(qual):
                continue
            info = project.functions[f"{m.name}.{qual}"]
            found += _declared_effects(project, m, info)
            found += _call_effects(project, m, info)
    return found


KNOWN_EFFECTS = IO_EFFECTS | WRITE_EFFECTS | FORBIDDEN_EFFECTS | {"Disk", "Clock"}


def _declared_effects(project: Project, m: Module, info: FunctionInfo) -> list[Finding]:
    found: list[Finding] = []
    unknown = info.effects - KNOWN_EFFECTS
    if unknown:
        found.append(finding(m, info.node, "UNKNOWN_EFFECT",
                             f"`{info.node.name}()` declares {_names(unknown)}, which isn't a WireWell effect, so no rule can check it.",
                             f"Use the effect it really has: {_names(KNOWN_EFFECTS)}. Email and texts are SendExternal; payments are MoveMoney."))
    impure = info.effects - PURE_ALLOWED_EFFECTS
    if m.layer in project.setting("PURE_LAYERS") and impure:
        found.append(finding(m, info.node, "PURE_LAYER_EFFECT",
                             f"`{m.layer}/` must be pure, but `{info.node.name}()` declares {_names(impure)}.",
                             "Move the I/O into data/ or app/, and pass the result in as a parameter."))
    forbidden = (info.effects & FORBIDDEN_EFFECTS) - switched_on(project)  # the owner may switch a breaker on, with a reason
    if forbidden and not m.rel.startswith(ONEOFF_PREFIX):
        found.append(finding(m, info.node, "FORBIDDEN_EFFECT",
                             f"`{info.node.name}()` declares {_names(forbidden)}, which project code may not use.",
                             "Write to a system you don't own through its API. Deletes belong in an approved scripts/oneoff/ script."))
    return found


def _call_effects(project: Project, m: Module, info: FunctionInfo) -> list[Finding]:
    adapters = set(project.setting("ADAPTER_LAYERS"))
    found: list[Finding] = []
    missing_effects: set[str] = set()
    first_approval_line: int | None = None
    carried = False  # does any call explain this function's money/message effects?
    deferred = deferred_call_ids(info.node)  # handlers declared here run later; they don't make this function effectful

    for call, in_deadline in calls_with_guard(info.node, {"deadline"}):
        name = call_name(call)
        callee = project.lookup(m, name) if name else None
        if callee is None:
            continue
        if id(call) not in deferred:
            missing_effects |= callee.effects - info.effects
            carried = carried or bool(callee.effects & APPROVAL_EFFECTS)
        is_adapter = callee.module.layer in adapters
        built_in_limit = _has_time_limit(callee.node)  # a connector that gives up on its own, e.g. @time_limit(seconds=30)
        if is_adapter and callee.effects & IO_EFFECTS and not in_deadline and not built_in_limit:
            found.append(finding(m, call, "NO_DEADLINE",
                                 f"`{name}()` talks to the network or a database with no deadline. "
                                 "A stalled connection would hang whatever is waiting on it, forever.",
                                 "Wrap the call in `with deadline(seconds=30):` and handle TimedOut."))
        if is_adapter and callee.effects & WRITE_EFFECTS:
            found += _idempotent(m, info, callee)
        if is_adapter and callee.effects & APPROVAL_EFFECTS:
            first_approval_line = min(first_approval_line or call.lineno, call.lineno)

    if missing_effects:
        found.append(finding(m, info.node, "EFFECT_UNDECLARED",
                             f"`{info.node.name}()` calls code that uses {_names(missing_effects)} but doesn't say so.",
                             f"Add them to its decorator: @uses({', '.join(sorted(info.effects | missing_effects))})."))
    if first_approval_line is not None and m.layer not in adapters:
        found += _approval(m, info, first_approval_line)
    elif info.effects & APPROVAL_EFFECTS and not carried and m.layer not in adapters:
        # It says it moves money or messages people, but nothing it calls is labelled that way (e.g. an email sent
        # through a connector marked only Net). It still needs a person's yes.
        found += _approval(m, info, info.node.end_lineno or info.node.lineno)
    return _dedupe(found)


def _has_time_limit(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`@time_limit(seconds=30)`: a positive number of seconds, not just the decorator's name."""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and call_name(dec) == "time_limit":
            values = [*dec.args, *(k.value for k in dec.keywords if k.arg == "seconds")]
            if any(isinstance(v, ast.Constant) and isinstance(v.value, (int, float)) and v.value > 0 for v in values):
                return True
    return False


def _idempotent(m: Module, info: FunctionInfo, callee: FunctionInfo) -> list[Finding]:
    if "idempotent" in info.decorator_names:
        return []
    return [finding(m, info.node, "NOT_IDEMPOTENT",
                    f"`{info.node.name}()` writes to an outside system ({_names(callee.effects & WRITE_EFFECTS)}) "
                    "with no idempotency key, so a retry can do it twice (double payments, duplicate records).",
                    '@idempotent(key="<what makes this write unique>"), e.g. @idempotent(key="batch.id").')]


def _approval(m: Module, info: FunctionInfo, first_send_line: int) -> list[Finding]:
    approved_before = any(
        isinstance(n, ast.Call) and call_name(n) == "approve" and n.lineno <= first_send_line
        for n in ast.walk(info.node)
    )
    if approved_before:
        return []
    return [finding(m, info.node, "UNAPPROVED_EFFECT",
                    f"`{info.node.name}()` moves money or contacts people outside with no approve(plan) before it.",
                    "Build a dry-run plan, then call approve(plan) before sending. Only a person can approve; agent messages never count.")]


def _names(effects: set[str] | frozenset[str]) -> str:
    return ", ".join(sorted(effects))


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, int]] = set()
    unique = []
    for f in findings:
        key = (f.code, f.path, f.line)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique
