# SPDX-License-Identifier: Apache-2.0
"""Load a WireWell project: its panel, its modules, and an index of every function and the effects it declares."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from wirewell import readable
from wirewell.astutil import declared_effects, decorators, dotted_name, iter_functions

PANEL_FILE = "panel.ww"
SOURCE_SUFFIX = ".ww"
TEST_SUFFIX = "_test.ww"

DEFAULT_PANEL: dict[str, object] = {
    "LAYERS": {},
    "ADAPTER_LAYERS": ["data"],
    "PURE_LAYERS": ["domain", "shared"],
    "STRICT_LAYERS": ["domain", "app"],
    "HELPER_LAYERS": ["shared"],
    "PAGE_LAYERS": ["ui"],
    "KIT_LAYERS": ["kit"],
}


class ProjectError(Exception):
    """The project itself can't be read (no panel, unparseable file)."""


@dataclass
class Module:
    name: str
    rel: str
    layer: str
    tree: ast.Module
    is_test: bool
    aliases: dict[str, str] = field(default_factory=dict)
    syntax: str = "python"  # or "readable": findings then speak the readable language

    def resolve(self, dotted: str) -> str:
        """Turn a name used in this module into a project-qualified name."""
        head, _, rest = dotted.partition(".")
        base = self.aliases.get(head, f"{self.name}.{head}")
        return f"{base}.{rest}" if rest else base


@dataclass(frozen=True)
class FunctionInfo:
    qualname: str
    module: Module
    node: ast.FunctionDef | ast.AsyncFunctionDef
    effects: frozenset[str]
    decorator_names: frozenset[str]


@dataclass
class Project:
    root: Path
    panel: dict[str, object]
    modules: dict[str, Module]
    functions: dict[str, FunctionInfo]

    def setting(self, key: str) -> list[str]:
        value = self.panel.get(key, DEFAULT_PANEL.get(key, []))
        return list(value) if isinstance(value, (list, tuple)) else []

    def layers(self) -> dict[str, list[str]]:
        value = self.panel.get("LAYERS", {})
        return {k: list(v) for k, v in value.items()} if isinstance(value, dict) else {}

    def source_modules(self) -> list[Module]:
        return [m for m in self.modules.values() if not m.is_test]

    def lookup(self, module: Module, dotted: str) -> FunctionInfo | None:
        return self.functions.get(module.resolve(dotted))

    def resolve_module(self, dotted: str) -> str | None:
        """The project module an import refers to, longest match first (`a.b.c` -> `a.b` if `c` is a name)."""
        parts = dotted.split(".")
        for end in range(len(parts), 0, -1):
            candidate = ".".join(parts[:end])
            if candidate in self.modules:
                return candidate
        return None


def load(root: Path) -> Project:
    panel_path = root / PANEL_FILE
    if not panel_path.exists():
        raise ProjectError(f"No {PANEL_FILE} in {root}. Run `ww init` or add one.")
    panel = {**DEFAULT_PANEL, **_read_panel(panel_path)}
    modules = {m.name: m for m in _read_modules(root)}
    functions = {info.qualname: info for m in modules.values() for info in _index(m)}
    return Project(root=root, panel=panel, modules=modules, functions=functions)


def _parse(path: Path, rel: str) -> ast.Module:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError as err:
        raise ProjectError(f"{rel}:{err.lineno}: not valid WireWell (Python) syntax: {err.msg}") from err


def _read_panel(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    if readable.is_readable_panel(text):
        try:
            return readable.read_panel(text)
        except readable.ReadableError as err:
            raise ProjectError(f"{PANEL_FILE}:{err.line}: {err.message}") from err
    tree = _parse(path, PANEL_FILE)
    values: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError as err:
                raise ProjectError(f"{PANEL_FILE}:{node.lineno}: panel values must be plain literals") from err
    return values


def _sources(root: Path) -> dict[str, tuple[Path, str, str, bool]]:
    """Every sheet: module name -> (path, rel, text, is it readable syntax)."""
    sources: dict[str, tuple[Path, str, str, bool]] = {}
    for path in sorted(root.rglob(f"*{SOURCE_SUFFIX}")):
        rel = path.relative_to(root).as_posix()
        if rel == PANEL_FILE or any(part.startswith(".") for part in Path(rel).parts):
            continue
        text = path.read_text(encoding="utf-8")
        sources[rel[: -len(SOURCE_SUFFIX)].replace("/", ".")] = (path, rel, text, readable.is_readable(text))
    return sources


def _sheet_index(sources: dict[str, tuple[Path, str, str, bool]]) -> readable.SheetIndex:
    return readable.SheetIndex({name: (text, is_r) for name, (_, _, text, is_r) in sources.items()})


def _read_modules(root: Path) -> list[Module]:
    sources = _sources(root)
    index = _sheet_index(sources)
    found = []
    for name, (path, rel, text, is_readable) in sources.items():
        tree = _readable_tree(text, index, name, rel) if is_readable else _parse(path, rel)
        module = Module(name=name, rel=rel, layer=rel.split("/")[0], tree=tree, is_test=rel.endswith(TEST_SUFFIX),
                        syntax="readable" if is_readable else "python")
        module.aliases = _aliases(tree)
        found.append(module)
    return found


def compiled_python(sheet: Path) -> str:
    """The Python-syntax WireWell a readable sheet compiles to, for `ww python`."""
    root = next((d for d in sheet.resolve().parents if (d / PANEL_FILE).exists()), None)
    if root is None:
        raise ProjectError(f"{sheet} isn't inside a WireWell project (no {PANEL_FILE} above it).")
    sources = _sources(root)
    rel = sheet.resolve().relative_to(root.resolve()).as_posix()
    name = rel[: -len(SOURCE_SUFFIX)].replace("/", ".")
    if name not in sources:
        raise ProjectError(f"{rel} isn't a WireWell sheet in {root}.")
    _, _, text, is_readable = sources[name]
    if not is_readable:
        return text  # already Python syntax
    try:
        return readable.to_python(text, _sheet_index(sources), name)
    except readable.ReadableError as err:
        raise ProjectError(f"{rel}:{err.line}: {err.message}") from err


def _readable_tree(text: str, index: readable.SheetIndex, name: str, rel: str) -> ast.Module:
    try:
        return readable.to_tree(text, index, name, rel)
    except readable.ReadableError as err:
        raise ProjectError(f"{rel}:{err.line}: {err.message}") from err


def _aliases(tree: ast.Module) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                aliases[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                aliases[a.asname or a.name] = f"{node.module}.{a.name}"
    return aliases


def _index(module: Module) -> list[FunctionInfo]:
    return [
        FunctionInfo(
            qualname=f"{module.name}.{qual}",
            module=module,
            node=node,
            effects=frozenset(declared_effects(node)),
            decorator_names=frozenset(decorators(node)),
        )
        for qual, node in iter_functions(module.tree)
    ]


def imported_names(tree: ast.Module) -> list[tuple[str, int]]:
    """Every absolute import target in a module, with its line: `from a.b import c` -> ("a.b.c", line)."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(a.name, node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found += [(f"{node.module}.{a.name}", node.lineno) for a in node.names]
    return found


def referenced_names(node: ast.AST) -> set[str]:
    """Every bare name and attribute name used under a node (for 'is this helper tested?')."""
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr)
            full = dotted_name(sub)
            if full:
                names.add(full)
    return names
