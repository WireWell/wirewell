# SPDX-License-Identifier: Apache-2.0
"""Write Python-syntax lines while remembering which readable line each came from, so findings point at the sheet."""

from __future__ import annotations

import ast


class Emitter:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.source: list[int] = []  # readable line for each Python line (1-based both)
        self.level = 0

    def line(self, text: str, source: int) -> None:
        self.lines.append("    " * self.level + text)
        self.source.append(source)

    def blank(self) -> None:
        self.lines.append("")
        self.source.append(self.source[-1] if self.source else 1)

    def indent(self) -> None:
        self.level += 1

    def dedent(self) -> None:
        self.level -= 1

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def remap_lines(tree: ast.AST, source: list[int]) -> None:
    """Rewrite every node's line numbers from the generated Python back to the readable sheet."""
    last = len(source)
    for node in ast.walk(tree):
        for attr in ("lineno", "end_lineno"):
            value = getattr(node, attr, None)
            if isinstance(value, int) and value >= 1:
                setattr(node, attr, source[min(value, last) - 1])
