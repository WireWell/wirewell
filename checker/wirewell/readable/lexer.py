# SPDX-License-Identifier: Apache-2.0
"""Split readable WireWell into lines of tokens, with indentation, notes (--) and strings handled once, here."""

from __future__ import annotations

from dataclasses import dataclass


class ReadableError(Exception):
    """A readable sheet that can't be understood. Carries the line so the message can point at it."""

    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line = line
        self.message = message


@dataclass(frozen=True)
class Token:
    kind: str  # NAME, NUMBER, STRING, OP
    text: str
    line: int


@dataclass
class Line:
    number: int          # 1-based line in the sheet where this logical line starts
    indent: int          # leading spaces
    tokens: list[Token]

    def words(self) -> list[str]:
        return [t.text for t in self.tokens]

    def starts_with(self, *phrase: str) -> bool:
        """True if the line begins with these words, e.g. starts_with("try", "for", "up", "to")."""
        texts = self.words()
        return len(texts) >= len(phrase) and all(a == b for a, b in zip(texts, phrase))


OPERATORS = ("<>", "<=", ">=", "(", ")", ",", ":", ".", "=", "<", ">", "+", "-", "*", "/", "&", "[", "]")
TAB_WIDTH = 4


def tokenize(text: str) -> list[Line]:
    """Every non-blank logical line. Brackets that stay open join the following lines into one."""
    lines: list[Line] = []
    pending: Line | None = None
    depth = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raw = raw.replace("\t", " " * TAB_WIDTH)
        tokens, depth_change = _tokens(raw, number)
        if pending is not None:
            pending.tokens += tokens
            depth += depth_change
            if depth <= 0:
                lines.append(pending)
                pending, depth = None, 0
            continue
        if not tokens:
            continue
        line = Line(number=number, indent=len(raw) - len(raw.lstrip(" ")), tokens=tokens)
        depth = depth_change
        if depth > 0:
            pending = line
        else:
            lines.append(line)
            depth = 0
    if pending is not None:
        raise ReadableError(pending.number, "A bracket opened on this line is never closed.")
    return lines


def _tokens(raw: str, number: int) -> tuple[list[Token], int]:
    tokens: list[Token] = []
    depth = 0
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch.isspace():
            i += 1
        elif raw.startswith("--", i):
            break  # a note to the reader runs to the end of the line
        elif ch == '"':
            text, i = _string(raw, i, number)
            tokens.append(Token("STRING", text, number))
        elif ch.isdigit():
            j = i
            while j < len(raw) and (raw[j].isdigit() or (raw[j] == "." and j + 1 < len(raw) and raw[j + 1].isdigit())):
                j += 1
            text = raw[i:j]
            if len(text) > 1 and text[0] == "0" and text[1] != ".":
                raise ReadableError(number, f'Write `{text}` without the leading zero. For codes like ZIP codes, use text in quotes: "{text}".')
            tokens.append(Token("NUMBER", text, number))
            i = j
        elif ch.isalpha() or ch == "_":
            j = i
            while j < len(raw) and (raw[j].isalnum() or raw[j] == "_"):
                j += 1
            tokens.append(Token("NAME", raw[i:j], number))
            i = j
        else:
            op = next((o for o in OPERATORS if raw.startswith(o, i)), None)
            if op is None:
                raise ReadableError(number, f"`{ch}` isn't part of WireWell. Words, numbers, \"text\" and + - * / & = <> < > ( ) , : . are.")
            depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(op, 0)
            tokens.append(Token("OP", op, number))
            i += len(op)
    return tokens, depth


def _string(raw: str, start: int, number: int) -> tuple[str, int]:
    """Text in double quotes. Two quotes in a row ("") mean one quote, as in a spreadsheet."""
    out = []
    i = start + 1
    while i < len(raw):
        if raw[i] == '"':
            if raw.startswith('""', i):
                out.append('"')
                i += 2
                continue
            return "".join(out), i + 1
        out.append(raw[i])
        i += 1
    raise ReadableError(number, "This text has an opening \" but no closing \".")
