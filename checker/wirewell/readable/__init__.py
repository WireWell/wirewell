# SPDX-License-Identifier: Apache-2.0
"""Readable WireWell: the syntax people read, compiled to the Python-syntax form every rule already checks."""

from __future__ import annotations

import ast
import re

from wirewell.readable.emit import remap_lines
from wirewell.readable.index import SheetIndex
from wirewell.readable.lexer import ReadableError
from wirewell.readable.panel import is_readable_panel, read_panel
from wirewell.readable.sheet import compile_sheet
from wirewell.readable.vocab import SHEET_STARTS


READABLE_FIRST_LINE = re.compile(
    r'(about|check)\s+"'                                  # about "..."   check "..."
    r'|use\s+[A-Za-z_]'                                   # use Photos, ...
    r'|(formula|action|page)\s+[A-Za-z_]\w*\s*(\(|as\b|=|$)'  # formula name(...)   action go()
    r'|(words|table|record)\s+[A-Za-z_]\w*\s*$'          # words summary   table Photos   record Step
    r'|let\s+[A-Za-z_]\w*\s*='                            # let tax_rate = 0.07
    r'|panel\s+for\s+"'                                  # panel for "..."
)


def is_readable(text: str) -> bool:
    """Readable if the first line (after `--` notes) has a readable shape. `words = {...}` is Python, `words summary` isn't."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("--"):
            continue
        return line.split(None, 1)[0] in SHEET_STARTS and READABLE_FIRST_LINE.match(line) is not None
    return False


def to_python(text: str, index: SheetIndex, module: str) -> str:
    """The Python-syntax WireWell a readable sheet compiles to (what `ww python` prints)."""
    return compile_sheet(text, index.for_module(module)).python


def to_tree(text: str, index: SheetIndex, module: str, rel: str) -> ast.Module:
    """Compile a readable sheet and parse it, with every line number pointing back at the sheet."""
    compiled = compile_sheet(text, index.for_module(module))
    try:
        tree = ast.parse(compiled.python, filename=rel)
    except SyntaxError as err:  # a compiler bug, not the author's: say so plainly
        line = compiled.source_lines[min(err.lineno or 1, len(compiled.source_lines)) - 1]
        raise ReadableError(line, f"WireWell couldn't translate this line ({err.msg}). Please report it.") from err
    remap_lines(tree, compiled.source_lines)
    return tree


__all__ = ["ReadableError", "SheetIndex", "is_readable", "is_readable_panel", "read_panel", "to_python", "to_tree"]
