# SPDX-License-Identifier: Apache-2.0
"""Readable expressions to Python expressions: spreadsheet operators, Yes/No, missing/blank, units and queries."""

from __future__ import annotations

import keyword

from wirewell.readable.lexer import ReadableError, Token
from wirewell.readable.vocab import TRUE_FALSE, UNIT_WORDS

COMPARE = {"=": "==", "<>": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">="}
ROW = "row_"  # the record a `where` condition is about


class Cursor:
    """Reads one line's tokens left to right."""

    def __init__(self, tokens: list[Token], line: int):
        self.tokens = tokens
        self.pos = 0
        self.line = line
        self.where_ends_value = False  # in `update T set f = v where ...`, `where` ends the value

    def peek(self, ahead: int = 0) -> Token | None:
        i = self.pos + ahead
        return self.tokens[i] if i < len(self.tokens) else None

    def at(self, *texts: str) -> bool:
        """True if the next tokens are exactly these words or symbols."""
        return all((t := self.peek(i)) is not None and t.text == x for i, x in enumerate(texts))

    def take(self, *texts: str) -> bool:
        if self.at(*texts):
            self.pos += len(texts)
            return True
        return False

    def expect(self, text: str, why: str) -> Token:
        tok = self.peek()
        if tok is None or tok.text != text:
            self.fail(why)
        self.pos += 1
        return tok

    def name(self, why: str) -> str:
        tok = self.peek()
        if tok is None or tok.kind != "NAME":
            self.fail(why)
        self.pos += 1
        return safe_name(tok.text, self.line)

    def done(self) -> bool:
        return self.pos >= len(self.tokens)

    def rest_text(self) -> str:
        return " ".join(t.text for t in self.tokens[self.pos:])

    def end(self, what: str) -> None:
        if not self.done():
            self.fail(f"Unexpected `{self.rest_text()}` after {what}.")

    def fail(self, message: str):
        raise ReadableError(self.line, message)


def safe_name(name: str, line: int) -> str:
    """Names become Python names, so Python's own keywords (if, class, return, ...) can't be used as one."""
    if keyword.iskeyword(name):
        raise ReadableError(line, f"`{name}` can't be used as a name here. Use another word, e.g. `{name}_value`.")
    return name


def expression(cur: Cursor) -> str:
    return _or(cur)


def condition(cur: Cursor) -> str:
    """A `where` condition over one record: `sent = No` -> `(row_.sent == False)`.

    Not a lambda: a filter runs now, so any call inside it counts as running now (its effects must be declared).
    `and`/`or`/`not` become `&`/`|`/`~`, so the runtime can build the condition once and test it on every record.
    """
    return _or(cur, row=True)


def _or(cur: Cursor, row: bool = False) -> str:
    left = _and(cur, row)
    while cur.take("or"):
        left = f"({left} {'|' if row else 'or'} {_and(cur, row)})"
    return left


def _and(cur: Cursor, row: bool) -> str:
    left = _not(cur, row)
    while cur.take("and"):
        left = f"({left} {'&' if row else 'and'} {_not(cur, row)})"
    return left


def _not(cur: Cursor, row: bool) -> str:
    if cur.take("not"):
        return f"({'~' if row else 'not '}{_not(cur, row)})"
    return _compare(cur, row)


def _compare(cur: Cursor, row: bool) -> str:
    if row:
        field = cur.name("In a `where`, each condition starts with a field name, e.g. `where sent = No`.")
        left = f"{ROW}.{field}"
    else:
        left = _concat(cur)
    if cur.take("is"):
        negate = cur.take("not")
        if cur.take("missing"):
            if row:  # a record condition is built now and tested on each record later, so it needs == (is can't be)
                return f"({left} {'!=' if negate else '=='} None)"
            return f"({left} is {'not ' if negate else ''}None)"
        if cur.take("blank"):
            return f"({left} {'!=' if negate else '=='} '')"
        cur.fail("After `is`, write `missing` (no value at all) or `blank` (empty text).")
    tok = cur.peek()
    if tok is not None and tok.kind == "OP" and tok.text in COMPARE:
        cur.pos += 1
        if cur.at("="):
            cur.fail("Compare with a single `=`, as in a spreadsheet formula.")
        return f"({left} {COMPARE[tok.text]} {_concat(cur)})"
    if row:
        cur.fail(f"The condition on `{left.removeprefix(ROW + '.')}` needs a comparison, e.g. `= No`.")
    return left


def _concat(cur: Cursor) -> str:
    parts = [_additive(cur)]
    while cur.take("&"):
        parts.append(_additive(cur))
    return parts[0] if len(parts) == 1 else f"join_text({', '.join(parts)})"


def _additive(cur: Cursor) -> str:
    left = _term(cur)
    while (tok := cur.peek()) is not None and tok.text in ("+", "-"):
        cur.pos += 1
        left = f"({left} {tok.text} {_term(cur)})"
    return left


def _term(cur: Cursor) -> str:
    left = _unary(cur)
    while (tok := cur.peek()) is not None and tok.text in ("*", "/"):
        cur.pos += 1
        left = f"({left} {tok.text} {_unary(cur)})"
    return left


def _unary(cur: Cursor) -> str:
    if cur.take("-"):
        return f"(-{_unary(cur)})"
    return _postfix(cur)


def _postfix(cur: Cursor) -> str:
    start = cur.peek()
    value = _primary(cur)
    queryable = start is not None and start.kind == "NAME" and start.text not in TRUE_FALSE and start.text not in ("missing", "blank")
    while True:
        if cur.take("."):
            if start is not None and start.kind == "NUMBER" and value == start.text:
                cur.fail(f"`{start.text}.` isn't a number. Write decimals with no spaces, e.g. `6.5`.")
            value = f"{value}.{cur.name('A name must follow the dot.')}"
        elif cur.at("("):
            value = f"{value}({arguments(cur)})"
        elif cur.take("["):
            index = expression(cur)
            cur.expect("]", "This `[` needs a closing `]`.")
            value = f"{value}[{index}]"
        elif cur.at("where") and queryable and not cur.where_ends_value:
            cur.pos += 1
            value = f"{value}.where({condition(cur)})"
        else:
            return value


def arguments(cur: Cursor) -> str:
    """`(a, b, name: c)` -> `a, b, name=c`. Assumes the cursor is on the `(`."""
    cur.expect("(", "Expected `(`.")
    args: list[str] = []
    while not cur.take(")"):
        if cur.done():
            cur.fail("This `(` needs a closing `)`.")
        tok, after = cur.peek(), cur.peek(1)
        if tok and tok.kind == "NAME" and after and after.text == ":":
            cur.pos += 2
            args.append(f"{safe_name(tok.text, cur.line)}={expression(cur)}")
        else:
            args.append(expression(cur))
        if not cur.take(","):
            cur.expect(")", "Separate the values with commas and close with `)`.")
            break
    return ", ".join(args)


def _primary(cur: Cursor) -> str:
    tok = cur.peek()
    if tok is None:
        cur.fail("A value is missing here.")
    if tok.kind == "NUMBER":
        cur.pos += 1
        unit = _unit(cur)
        return f"Quantity({tok.text}, {unit!r})" if unit else tok.text
    if tok.kind == "STRING":
        cur.pos += 1
        return repr(tok.text)
    if tok.text == "[":
        return _list(cur)
    if tok.text == "(":
        cur.pos += 1
        inner = expression(cur)
        cur.expect(")", "This `(` needs a closing `)`.")
        return f"({inner})"
    if tok.kind == "NAME":
        if cur.take("ask", "the", "owner"):
            question = cur.peek()
            if question is None or question.kind != "STRING":
                cur.fail('Write the question in quotes: ask the owner "Where is the email kept?"')
            cur.pos += 1
            return f"unknown({question.text!r})"
        cur.pos += 1
        if tok.text in TRUE_FALSE:
            return TRUE_FALSE[tok.text]
        if tok.text not in ("missing", "blank"):
            safe_name(tok.text, cur.line)
        if tok.text == "missing":
            return "None"
        if tok.text == "blank":
            return "''"
        if tok.text in ("let", "give", "stop", "skip"):
            cur.fail(f"`{tok.text}` starts a step, so it can't be used inside a value.")
        after = cur.peek()
        if after is not None and after.kind == "NUMBER":
            cur.fail(f"`{tok.text} {after.text}` isn't a value. Write just `{after.text}`, or name it: `{tok.text}_id: {after.text}`.")
        return tok.text
    cur.fail(f"`{tok.text}` can't start a value.")


def _list(cur: Cursor) -> str:
    """`["a", "b", "c"]`: a list of values. It may run over several lines, and may end with a comma."""
    cur.expect("[", "Expected `[`.")
    items: list[str] = []
    while not cur.take("]"):
        if cur.done():
            cur.fail("This `[` needs a closing `]`.")
        items.append(expression(cur))
        if not cur.take(","):
            cur.expect("]", "Separate the values in a list with commas and close it with `]`.")
            break
    return f"[{', '.join(items)}]"


def _unit(cur: Cursor) -> str:
    words: list[str] = []
    while (tok := cur.peek()) is not None and tok.kind == "NAME" and tok.text in UNIT_WORDS:
        words.append(tok.text)
        cur.pos += 1
    return " ".join(words)
