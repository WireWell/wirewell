# SPDX-License-Identifier: Apache-2.0
"""`ww context`: the project map an AI reads before writing code, so it reuses what exists instead of reinventing it."""

from __future__ import annotations

import ast
from pathlib import Path

from wirewell.astutil import iter_functions
from wirewell.project import Project, load


def render(root: Path) -> str:
    project = load(root)
    lines = [f"# Project map: {project.panel.get('PROJECT', root.name)}", "", "## Layers (imports point down only)"]
    for layer, allowed in project.layers().items():
        lines.append(f"- {layer} → {', '.join(allowed) or '(nothing)'}")
    breakers = project.panel.get("BREAKERS")
    if isinstance(breakers, dict) and breakers:
        lines += ["", "## Breakers (what the app may do; only the owner switches them)"]
        for name, state in breakers.items():
            on = isinstance(state, dict) and state.get("on")
            lines.append(f"- {name}: ON because \"{state.get('because', '')}\"" if on else f"- {name}: OFF")
    lines += ["", "## Modules"]
    for m in sorted(project.source_modules(), key=lambda m: m.rel):
        lines.append(f"- {m.rel}: {(ast.get_docstring(m.tree) or '(no purpose line)').splitlines()[0]}")
    lines += ["", "## Shared helpers (use these; never write a second copy)"]
    lines += _public_functions(project, set(project.setting("HELPER_LAYERS")))
    lines += ["", "## Kit components (pages may draw only with these; never guess a name)"]
    lines += _public_functions(project, set(project.setting("KIT_LAYERS")))
    return "\n".join(lines) + "\n"


def _public_functions(project: Project, layers: set[str]) -> list[str]:
    found = []
    for m in sorted(project.source_modules(), key=lambda m: m.rel):
        if m.layer not in layers:
            continue
        for qual, node in iter_functions(m.tree):
            if not qual.startswith("_") and "." not in qual:
                doc = (ast.get_docstring(node) or "").splitlines()
                found.append(f"- {m.name}.{qual}{_signature(node)}" + (f": {doc[0]}" if doc else ""))
    return found or ["- (none yet)"]


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = ast.unparse(node.args)
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"({args}){returns}"
