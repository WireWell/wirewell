# SPDX-License-Identifier: Apache-2.0
"""Page rules: every page handles loading, empty, failed and ready, and words on screen come from wording/."""

from __future__ import annotations

import ast

from wirewell.astutil import call_name, decorators, deferred_call_ids, iter_functions
from wirewell.findings import Finding
from wirewell.project import Module, Project
from wirewell.rules.common import APPROVAL_EFFECTS, PAGE_STATES, WRITE_EFFECTS, finding

NOT_SHOWN_TO_USERS = frozenset({"unknown", "sourced", "allow"})  # questions and notes for people building the app


def check(project: Project) -> list[Finding]:
    page_layers = set(project.setting("PAGE_LAYERS"))
    found: list[Finding] = []
    for m in project.source_modules():
        if m.layer in page_layers:
            found += _missing_states(m) + _raw_wording(m) + _page_side_effects(project, m)
    return found


def _page_side_effects(project: Project, m: Module) -> list[Finding]:
    """Showing a page must never change anything: a reload would send the email or the payment again."""
    found: list[Finding] = []
    for qual, node in iter_functions(m.tree):
        if "page" not in decorators(node):
            continue
        deferred = deferred_call_ids(node)  # button handlers run on tap, not on render
        for call in (n for n in ast.walk(node) if isinstance(n, ast.Call) and id(n) not in deferred):
            for target in _called_or_loaded(call):
                callee = project.lookup(m, target)
                acting = callee.effects & (WRITE_EFFECTS | APPROVAL_EFFECTS) if callee else frozenset()
                if acting:
                    found.append(finding(m, call, "PAGE_SIDE_EFFECT",
                                         f"Page `{qual}` runs `{target}()` while it renders, and that uses {', '.join(sorted(acting))}. "
                                         "Every reload or revisit would do it again.",
                                         "Run the action from a button handler (kit.button(..., on_tap=...)) and let the page only read its result."))
    return found


def _called_or_loaded(call: ast.Call) -> list[str]:
    """The function a page calls, plus the one it hands to load(fn, ...)."""
    names = [call_name(call)] if call_name(call) else []
    if call_name(call) == "load" and call.args:
        loaded = call.args[0]
        if isinstance(loaded, (ast.Name, ast.Attribute)):
            names.append(ast.unparse(loaded))
    return [n for n in names if n]


def _missing_states(m: Module) -> list[Finding]:
    found: list[Finding] = []
    for qual, node in iter_functions(m.tree):
        if "page" not in decorators(node):
            continue
        handled = {
            _pattern_name(p.cls) for p in ast.walk(node) if isinstance(p, ast.MatchClass)
        }
        missing = [s for s in PAGE_STATES if s not in handled]
        if missing:
            found.append(finding(m, node, "MISSING_STATE",
                                 f"Page `{qual}` doesn't handle {', '.join(missing)}. An unhandled state shows a blank screen.",
                                 "Add a `case " + "(): / case ".join(missing) + "():` arm returning a kit component."))
    return found


def _pattern_name(cls: ast.expr) -> str:
    if isinstance(cls, ast.Name):
        return cls.id
    if isinstance(cls, ast.Attribute):
        return cls.attr
    return ""


def _raw_wording(m: Module) -> list[Finding]:
    docstrings = _docstring_nodes(m.tree) | _notes_for_builders(m.tree)
    return [
        finding(m, node, "RAW_WORDING",
                f'"{node.value[:40]}" is text a user will read, written inline on a page.',
                "Put the sentence in wording/ and refer to it (e.g. wording.summary.no_items), so every screen says it the same way.")
        for node in ast.walk(m.tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and id(node) not in docstrings and _reads_like_words(node.value)
    ]


def _notes_for_builders(tree: ast.Module) -> set[int]:
    """String arguments to unknown(...), sourced(...), allow(...): addressed to people building the app, not users."""
    return {
        id(arg)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and (call_name(call) or "").rsplit(".", 1)[-1] in NOT_SHOWN_TO_USERS
        for arg in [*call.args, *(k.value for k in call.keywords)]
    }


def _docstring_nodes(tree: ast.Module) -> set[int]:
    owners = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    ids = set()
    for owner in owners:
        body = owner.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            ids.add(id(body[0].value))
    return ids


def _reads_like_words(text: str) -> bool:
    words = [w for w in text.split() if any(c.isalpha() for c in w)]
    return len(words) >= 2
