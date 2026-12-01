# SPDX-License-Identifier: Apache-2.0
"""Architecture rules: every module states its purpose, sits in a declared layer, imports one way, and never in a circle."""

from __future__ import annotations

import ast

from wirewell.findings import Finding
from wirewell.project import Module, Project, imported_names
from wirewell.rules.common import finding


def check(project: Project) -> list[Finding]:
    return _purpose(project) + _layers(project) + _cycles(project)


def _purpose(project: Project) -> list[Finding]:
    return [
        finding(m, None, "MODULE_PURPOSE",
                "This module has no docstring saying what it is for. `ww context` shows that line to the AI.",
                'Add a one-line docstring at the top, e.g. """Send a survey\'s photos to the office."""')
        for m in project.source_modules()
        if ast.get_docstring(m.tree) is None
    ]


def _layers(project: Project) -> list[Finding]:
    layers = project.layers()
    if not layers:
        return []
    found: list[Finding] = []
    for m in project.source_modules():
        if m.layer not in layers:
            found.append(finding(m, None, "UNKNOWN_LAYER",
                                 f"Folder `{m.layer}/` is not a layer in panel.ww.",
                                 f"Move the file into a declared layer, or ask a human to add `{m.layer}` to LAYERS."))
            continue
        allowed = set(layers[m.layer]) | {m.layer}
        for target, line in imported_names(m.tree):
            resolved = project.resolve_module(target)
            if resolved is None:
                continue
            target_layer = project.modules[resolved].layer
            if target_layer not in allowed:
                found.append(Finding(
                    code="LAYER_IMPORT", path=m.rel, line=line,
                    message=f"`{m.layer}` may not import `{target_layer}` ({resolved}). Imports only point down the layers in panel.ww.",
                    fix=f"Move what you need from {resolved} into a layer `{m.layer}` may use (often shared/ or domain/)."))
    return found


def _graph(project: Project) -> dict[str, list[tuple[str, int]]]:
    graph: dict[str, list[tuple[str, int]]] = {}
    for m in project.source_modules():
        edges = []
        for target, line in imported_names(m.tree):
            resolved = project.resolve_module(target)
            if resolved and resolved != m.name and not project.modules[resolved].is_test:
                edges.append((resolved, line))
        graph[m.name] = edges
    return graph


def _cycles(project: Project) -> list[Finding]:
    graph = _graph(project)
    reported: set[frozenset[str]] = set()
    found: list[Finding] = []
    for start in sorted(graph):
        path = _find_cycle(graph, start)
        if path is None or frozenset(path) in reported:
            continue
        reported.add(frozenset(path))
        module: Module = project.modules[path[0]]
        line = next(ln for target, ln in graph[path[0]] if target == path[1])
        loop = " → ".join(project.modules[n].rel for n in path + [path[0]])
        found.append(Finding(
            code="CYCLE", path=module.rel, line=line,
            message=f"Circular import: {loop}",
            fix="Move the part both modules need into a lower layer (shared/ or domain/) and import it from both."))
    return found


def _find_cycle(graph: dict[str, list[tuple[str, int]]], start: str) -> list[str] | None:
    """The shortest import loop that starts and ends at `start`, if any (breadth-first)."""
    frontier: list[list[str]] = [[start]]
    seen = {start}
    while frontier:
        next_frontier = []
        for path in frontier:
            for target, _ in graph.get(path[-1], []):
                if target == start:
                    return path
                if target not in seen:
                    seen.add(target)
                    next_frontier.append(path + [target])
        frontier = next_frontier
    return None
