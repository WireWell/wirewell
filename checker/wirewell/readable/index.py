# SPDX-License-Identifier: Apache-2.0
"""What every sheet in a project offers, so `use` and `touches:` in one sheet can find things in another."""

from __future__ import annotations

import ast
import keyword

from wirewell.readable.lexer import ReadableError
from wirewell.readable.sheet import exported_names
from wirewell.readable.vocab import TABLE_WRITE


class SheetIndex:
    """Built once per project from {module name: (text, is_readable)}; answers one sheet's questions at a time."""

    def __init__(self, sources: dict[str, tuple[str, bool]]):
        self.modules = set(sources)
        self.exports: dict[str, dict[str, str]] = {}   # module -> {name: kind}
        self.effects: dict[str, frozenset[str]] = {}   # Python module -> effects its functions declare
        for module, (text, readable) in sources.items():
            if readable:
                self.exports[module] = exported_names(text)
            else:
                self.exports[module], self.effects[module] = _python_exports(text)
        self.current = ""

    def for_module(self, module: str) -> SheetIndex:
        self.current = module
        return self

    def import_for(self, item: str, line: int) -> str:
        return _checked(self._import_for(item, line), line)

    def _import_for(self, item: str, line: int) -> str:
        if item.startswith("words."):
            block = item[len("words."):]
            owner = self._owner(block, line, kinds={"words"})
            return f"from {owner} import {block} as words"
        if "." in item or " " in item:
            raise ReadableError(line, f"`use {item}`: name a table, formula, action, connector or `words.<name>`.")
        owners = [m for m, names in self.exports.items() if item in names and m != self.current]
        if len(owners) == 1:
            return f"from {owners[0]} import {item}"
        if len(owners) > 1:
            raise ReadableError(line, f"`{item}` is defined in more than one sheet ({', '.join(sorted(owners))}). Rename one.")
        modules = [m for m in self.modules if m.rsplit(".", 1)[-1] == item and m != self.current]
        if len(modules) == 1:
            parent, _, leaf = modules[0].rpartition(".")
            return f"from {parent} import {leaf}" if parent else f"import {leaf}"
        if len(modules) > 1:
            raise ReadableError(line, f"More than one sheet is called `{item}` ({', '.join(sorted(modules))}). Rename one.")
        raise ReadableError(line, f"`use {item}`: no sheet in this project defines `{item}`.")

    def touch_effects(self, item: str) -> frozenset[str] | None:
        """A table or connector named in `touches:`: what it does to the outside world."""
        for names in self.exports.values():
            if names.get(item) == "table":
                return frozenset(TABLE_WRITE)
        for module, effects in self.effects.items():
            if module.rsplit(".", 1)[-1] == item:
                return effects or frozenset({"Net"})
        return None

    def _owner(self, name: str, line: int, kinds: set[str]) -> str:
        owners = [m for m, names in self.exports.items() if names.get(name) in kinds]
        if len(owners) != 1:
            found = "no sheet" if not owners else f"several sheets ({', '.join(sorted(owners))})"
            raise ReadableError(line, f"`words.{name}`: {found} defines `words {name}`.")
        return owners[0]


def _checked(statement: str, line: int) -> str:
    """Every folder and file name in an import must be a plain name, or Python can't import it."""
    module = statement.split()[1]
    for part in module.split("."):
        if not part.isidentifier() or keyword.iskeyword(part):
            raise ReadableError(line, f"The sheet or folder name `{part}` can't be used from other sheets. Rename it with "
                                      "letters, digits and _ only, not starting with a digit (e.g. `rates_2024.ww`).")
    return statement


def _python_exports(text: str) -> tuple[dict[str, str], frozenset[str]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}, frozenset()  # reported properly when the module itself is loaded
    names: dict[str, str] = {}
    effects: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names[node.name] = "python"
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and getattr(dec.func, "id", None) == "uses":
                    effects |= {a.id for a in dec.args if isinstance(a, ast.Name)}
    return names, frozenset(effects)

