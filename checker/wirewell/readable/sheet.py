# SPDX-License-Identifier: Apache-2.0
"""Compile one readable sheet (about, use, formula, action, table, words, page, check) to Python-syntax WireWell."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Protocol

from wirewell.readable.emit import Emitter
from wirewell.readable.expr import Cursor, arguments, condition, expression, safe_name
from wirewell.readable.lexer import Line, ReadableError, tokenize
from wirewell.readable.vocab import ANYTHING, COUNT_WORDS, READ_ONLY_DROPS, RESERVED, SECONDS_PER, TABLE_READ, TABLE_WRITE, TOUCH_WORDS

DECLARATIONS = ("record", "formula", "action", "page", "words", "table", "check")


class Resolver(Protocol):
    """What a sheet needs to know about the rest of the project."""

    def import_for(self, item: str, line: int) -> str: ...

    def touch_effects(self, item: str) -> frozenset[str] | None: ...


@dataclass(frozen=True)
class Compiled:
    python: str
    source_lines: list[int]  # readable line for each Python line


def compile_sheet(text: str, resolver: Resolver) -> Compiled:
    lines = tokenize(text)
    out = Emitter()
    _about(lines, out)
    i = 1 if lines and lines[0].starts_with("about") else 0
    while i < len(lines):
        line = lines[i]
        if line.indent:
            raise ReadableError(line.number, "This line is indented, but nothing above it starts a block.")
        body, nxt = _block(lines, i)
        head = line.words()[0]
        if head == "about":
            raise ReadableError(line.number, "`about` goes on the first line of the sheet, once.")
        if head == "use":
            _use(line, resolver, out)
        elif head == "let":
            _top_let(line, out)
        elif head in DECLARATIONS:
            out.blank()
            COMPILERS[head](line, body, resolver, out)
        else:
            raise ReadableError(line.number, f"A sheet is made of about, use, {', '.join(DECLARATIONS)}. `{head}` isn't one of them.")
        if body and head in ("use", "let"):
            raise ReadableError(body[0].number, "Nothing belongs indented under this line.")
        i = nxt
    return Compiled(python=out.text(), source_lines=out.source)


# --- structure -------------------------------------------------------------

def _block(lines: list[Line], i: int) -> tuple[list[Line], int]:
    """The lines indented under lines[i], and the index after them."""
    j = i + 1
    while j < len(lines) and lines[j].indent > lines[i].indent:
        j += 1
    return lines[i + 1:j], j


def _siblings(body: list[Line]):
    """Walk a block's own lines, each with the lines indented under it."""
    if not body:
        return
    indent = body[0].indent
    i = 0
    while i < len(body):
        line = body[i]
        if line.indent != indent:
            raise ReadableError(line.number, "This line's indentation doesn't line up with the lines above it.")
        children, i = _block(body, i)
        yield line, children


def _no_children(children: list[Line]) -> None:
    """Lines indented under a line that takes none are an error, never silently dropped."""
    if children:
        raise ReadableError(children[0].number, "Nothing belongs indented under the line above. Line it up with the other steps.")


def _about(lines: list[Line], out: Emitter) -> None:
    if not lines or not lines[0].starts_with("about"):
        return
    cur = Cursor(lines[0].tokens, lines[0].number)
    cur.take("about")
    tok = cur.peek()
    if tok is None or tok.kind != "STRING":
        cur.fail('Say what the sheet is for, in quotes: about "Send a survey\'s photos to the office."')
    cur.pos += 1
    cur.end("the about line")
    out.line(repr(tok.text), lines[0].number)


def _use(line: Line, resolver: Resolver, out: Emitter) -> None:
    items = _split_commas(line.tokens[1:])
    if not items:
        raise ReadableError(line.number, "`use` needs at least one name, e.g. `use Photos, words.sending`.")
    for item in items:
        text = ""
        for prev, tok in zip([None, *item], item):
            joined = tok.text == "." or (prev is not None and prev.text == ".")
            text += tok.text if joined or not text else f" {tok.text}"
        out.line(resolver.import_for(text.removeprefix("api "), line.number), line.number)


def _top_let(line: Line, out: Emitter) -> None:
    cur = Cursor(line.tokens, line.number)
    cur.take("let")
    name = _new_name(cur, "`let` needs a name: let tax_rate = 0.07")
    cur.expect("=", "Write `let name = value`.")
    out.line(f"{name} = {expression(cur)}", line.number)
    cur.end("the value")


def _split_commas(tokens):
    items, current, depth = [], [], 0
    for t in tokens:
        depth += {"(": 1, ")": -1}.get(t.text, 0)
        if t.text == "," and depth == 0:
            items.append(current)
            current = []
        else:
            current.append(t)
    if current:
        items.append(current)
    return items


def _header(line: Line, keyword: str) -> tuple[Cursor, str, str]:
    """`keyword name(a: Type, b: Type)` -> (cursor after the params, name, python params)."""
    cur = Cursor(line.tokens, line.number)
    cur.take(keyword)
    name = cur.name(f"`{keyword}` needs a name, e.g. `{keyword} send_photos(survey: Survey)`.")
    params = _params(cur) if cur.at("(") else ""
    return cur, name, params


def _params(cur: Cursor) -> str:
    cur.expect("(", "Expected `(`.")
    params = []
    defaulted = None
    while not cur.take(")"):
        pname = _new_name(cur, "Each input needs a name and a type, e.g. `survey: Survey`.")
        cur.expect(":", f"Give `{pname}` a type, e.g. `{pname}: Survey`.")
        words = []
        while not cur.done() and not cur.at(",") and not cur.at(")") and not cur.at("="):
            words.append(cur.peek().text)
            cur.pos += 1
        default = f" = {expression(cur)}" if cur.take("=") else ""
        if not default and defaulted:
            cur.fail(f"`{pname}` has no starting value, but `{defaulted}` before it does. Put the inputs with a starting value last.")
        defaulted = defaulted or (pname if default else None)
        params.append(f"{pname}: {_type(words)}{default}")
        if not cur.take(","):
            cur.expect(")", "Close the inputs with `)`.")
            break
    return ", ".join(params)


def _new_name(cur: Cursor, why: str) -> str:
    """A name the author is creating (an input, a value, a loop item, a field). Language words are refused."""
    tok = cur.peek()
    name = cur.name(why)
    if name in RESERVED:
        raise ReadableError(tok.line, f"`{name}` is a WireWell word, so it can't be used as a name. Try another word, e.g. `{name}_count`.")
    return name


def _type(words: list[str]) -> str:
    """`Text` -> Text, `List of Step` -> list[Step], anything else (`Yes/No`) stays as its words."""
    text = " ".join(words).replace(" / ", "/")
    if text == "List":
        return "list"
    if text.startswith("List of "):
        return f"list[{_type(text[len('List of '):].split())}]"
    return text if re.fullmatch(r"[A-Za-z_]\w*", text) else repr(text)


# --- steps (the body of formulas, actions and checks) ------------------------

def _steps(body: list[Line], out: Emitter, where: str) -> None:
    lines = list(_siblings(body))
    if not lines:
        return
    i = 0
    while i < len(lines):
        line, children = lines[i]
        if line.starts_with("try", "for", "up", "to"):
            fails = lines[i + 1] if i + 1 < len(lines) and lines[i + 1][0].starts_with("if", "it", "fails", "with") else None
            _try(line, children, fails, out, where)
            i += 2 if fails else 1
            continue
        if line.starts_with("otherwise"):
            raise ReadableError(line.number, "`otherwise` must come straight after an `if` block.")
        if line.starts_with("if", "it", "fails", "with"):
            raise ReadableError(line.number, "`if it fails with` must come straight after a `try for up to` block.")
        if line.starts_with("if"):
            i = _if_chain(lines, i, out, where)
            continue
        _step(line, children, out, where)
        i += 1


def _if_chain(lines, i: int, out: Emitter, where: str) -> int:
    keyword = "if"
    closed = False  # a plain `otherwise` was seen: nothing may follow it
    while i < len(lines):
        line, children = lines[i]
        cur = Cursor(line.tokens, line.number)
        if closed:
            cur.fail("A plain `otherwise` comes last. Nothing else can follow it in the same `if`.")
        if keyword == "if":
            cur.take("if")
            out.line(f"if {expression(cur)}:", line.number)
        elif cur.take("otherwise", "if"):
            out.line(f"elif {expression(cur)}:", line.number)
        elif cur.take("otherwise"):
            out.line("else:", line.number)
            closed = True
        cur.end("the condition")
        _nested(line, children, out, where)
        i += 1
        if i < len(lines) and lines[i][0].starts_with("otherwise"):
            keyword = "otherwise"
            continue
        return i
    return i


def _nested(line: Line, children: list[Line], out: Emitter, where: str) -> None:
    if not children:
        raise ReadableError(line.number, "Indent the steps that belong under this line.")
    out.indent()
    _steps(children, out, where)
    out.dedent()


def _try(line: Line, children: list[Line], fails, out: Emitter, where: str) -> None:
    cur = Cursor(line.tokens, line.number)
    cur.take("try", "for", "up", "to")
    amount = cur.peek()
    if amount is None or amount.kind != "NUMBER":
        cur.fail("Say how long, e.g. `try for up to 30 seconds`.")
    cur.pos += 1
    unit = cur.name("Give the time a unit: seconds, minutes or hours.")
    if unit not in SECONDS_PER:
        cur.fail(f"`{unit}` isn't a time unit. Use seconds, minutes or hours.")
    cur.end("the time limit")
    seconds = float(amount.text) * SECONDS_PER[unit]
    seconds_text = str(int(seconds)) if seconds.is_integer() else str(seconds)
    if fails is None:
        out.line(f"with deadline(seconds={seconds_text}):", line.number)
        _nested(line, children, out, where)
        return
    fline, fchildren = fails
    fcur = Cursor(fline.tokens, fline.number)
    fcur.take("if", "it", "fails", "with")
    problems = []
    while True:
        problem = fcur.name("Name the problems you handle, e.g. `if it fails with Timeout, Offline`.")
        problems.append("Exception" if problem == ANYTHING else problem)
        if not fcur.take(","):
            break
    fcur.end("the list of problems")
    out.line("try:", line.number)
    out.indent()
    out.line(f"with deadline(seconds={seconds_text}):", line.number)
    _nested(line, children, out, where)
    out.dedent()
    out.line(f"except ({', '.join(problems)},) as problem:", fline.number)
    _nested(fline, fchildren, out, where + " failed")  # `stop` here means it didn't finish (see _step)


def _step(line: Line, children: list[Line], out: Emitter, where: str) -> None:
    cur = Cursor(line.tokens, line.number)
    n = line.number
    if cur.take("for", "each"):
        name = _new_name(cur, "Write `for each photo in Photos where sent = No`.")
        cur.expect("in", "Write `for each photo in ...`.")
        out.line(f"for {name} in {expression(cur)}:", n)
        cur.end("the list")
        _nested(line, children, out, where)
        return
    if children:
        raise ReadableError(children[0].number, "Nothing belongs indented under this line.")
    if cur.take("let"):
        name = _new_name(cur, "`let` needs a name: let total = 0")
        cur.expect("=", "Write `let name = value`.")
        out.line(f"{name} = {expression(cur)}", n)
    elif cur.take("give", "back"):
        out.line(f"return {expression(cur)}", n)
    elif cur.take("stop"):
        # Stopping after a problem isn't finishing: `only once per` must let it be tried again.
        out.line("return stopped_(problem)" if where.endswith(" failed") else "return None", n)
    elif cur.take("skip"):
        out.line("continue", n)
    elif cur.take("ask", "a", "person", "to", "confirm"):
        out.line(f"approve({expression(cur)})", n)
    elif cur.take("tell", "the", "owner"):
        out.line(f"tell_owner({expression(cur)})", n)
    elif cur.take("update"):
        out.line(_update(cur), n)
    elif cur.take("add", "to"):
        table = cur.name("Write `add to Vendors (name: ..., tax_id: ...)`.")
        if not cur.at("("):
            cur.fail(f"List the fields in brackets: add to {table} (name: ..., tax_id: ...)")
        out.line(f"{table}.add({arguments(cur)})", n)
    elif cur.take("expect"):
        if where.split()[0] != "check":
            cur.fail("`expect` belongs in a `check`.")
        out.line(f"assert {expression(cur)}", n)
    elif cur.at("pretend"):
        cur.fail("`pretend` lines go at the top of a `check`, before the steps.")
    elif cur.at("show") or cur.at("button"):
        cur.fail(f"`{line.words()[0]}` belongs in a `page`.")
    else:
        value = expression(cur)
        if not isinstance(ast.parse(value, mode="eval").body, ast.Call):
            cur.fail("This line doesn't do anything. Start it with let, if, for each, update, add to ... or call an action. "
                     "(`=` compares; a value can't be changed after `let`, and a record changes with `update ... set ... where ...`.)")
        out.line(value, n)
    cur.end("this step")


def _update(cur: Cursor) -> str:
    table = cur.name("Write `update Photos set sent = Yes where id = photo.id`.")
    cur.expect("set", f"Write `update {table} set field = value where ...`.")
    cur.where_ends_value = True
    sets = []
    while True:
        field = cur.name("Name the field to set, e.g. `set sent = Yes`.")
        cur.expect("=", f"Write `set {field} = value`.")
        sets.append(f"{field}={expression(cur)}")
        if not cur.take(","):
            break
    cur.where_ends_value = False
    if not cur.take("where"):
        cur.fail("Say which records with `where`, e.g. `where id = photo.id`. Updating every record by accident is how data gets lost.")
    return f"{table}.update(where={condition(cur)}, {', '.join(sets)})"


# --- declarations ------------------------------------------------------------

def _formula(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur, name, params = _header(line, "formula")
    returns = ""
    if cur.take("as"):
        words = []
        while not cur.done() and not cur.at("="):
            words.append(cur.peek().text)
            cur.pos += 1
        returns = f" -> {_type(words)}"
    out.line(f"def {name}({params}){returns}:", line.number)
    out.indent()
    if cur.take("="):
        out.line(f"return {expression(cur)}", line.number)
        cur.end("the formula")
        if body:
            raise ReadableError(body[0].number, "A one-line formula (`= ...`) has nothing indented under it.")
    elif body and body[0].starts_with("="):
        first = Cursor(body[0].tokens, body[0].number)
        first.take("=")
        out.line(f"return {expression(first)}", body[0].number)
        first.end("the formula")
        if len(body) > 1:
            raise ReadableError(body[1].number, "A formula written as `= ...` is one value. Use `give back` for a formula with steps.")
    elif body:
        cur.end("the formula's name")
        _steps(body, out, "formula")
    else:
        raise ReadableError(line.number, "A formula needs a value: `= ...` on the next line, or steps ending in `give back`.")
    out.dedent()


def _action(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur, name, params = _header(line, "action")
    cur.end("the action's inputs")
    effects: set[str] = set()
    decorators: list[tuple[str, int]] = []
    steps: list[Line] = []
    rows = list(_siblings(body))
    for row, children in rows:
        if row.starts_with("touches", ":"):
            _no_children(children)
            effects |= _touches(row, resolver)
        elif row.starts_with("one", "at", "a", "time", "per"):
            _no_children(children)
            decorators.append((f'serial_per("{_per(row, 5)}")', row.number))
        elif row.starts_with("only", "once", "per"):
            _no_children(children)
            decorators.append((f'idempotent(key="{_per(row, 3)}")', row.number))
        else:
            steps.append(row)
            steps.extend(children)
    for text, n in decorators:
        if text.startswith("serial_per"):
            out.line(f"@{text}", n)
    if effects:
        out.line(f"@uses({', '.join(sorted(effects))})", line.number)
    for text, n in decorators:
        if text.startswith("idempotent"):
            out.line(f"@{text}", n)
    out.line(f"def {name}({params}):", line.number)
    out.indent()
    if steps:
        _steps(steps, out, "action")
    else:
        out.line("return None", line.number)
    out.dedent()


def _per(row: Line, skip: int) -> str:
    rest = row.tokens[skip:]
    text = "".join(t.text for t in rest)
    plain = all(t.kind == "NAME" or t.text == "." for t in rest)
    if not rest or not plain or not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", text):
        raise ReadableError(row.number, "Say what it's per with a name, e.g. `only once per photo` or `only once per batch.id`.")
    return text


def _touches(row: Line, resolver: Resolver) -> set[str]:
    effects: set[str] = set()
    for item in _split_commas(row.tokens[2:]):
        words = [t.text for t in item]
        mode = None
        if len(words) >= 3 and words[-3] == "(" and words[-1] == ")":
            mode, words = words[-2], words[:-3]
        if mode not in (None, "read", "write"):
            raise ReadableError(row.number, f"`({mode})` should be `(read)` or `(write)`.")
        thing = " ".join(words)
        found = TOUCH_WORDS.get(thing)
        if found is None:
            found = resolver.touch_effects(thing)
        if found is None:
            raise ReadableError(row.number, f"`touches:` doesn't know `{thing}`. Use internet, device storage, bank, "
                                            "customer email, database, clock, or the name of a table or connector.")
        effects |= found - READ_ONLY_DROPS if mode == "read" else found
    return effects


def _words(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur = Cursor(line.tokens, line.number)
    cur.take("words")
    name = cur.name("Name the set of words, e.g. `words summary`.")
    cur.end("the name")
    out.line(f"class {name}:", line.number)
    out.indent()
    if not body:
        raise ReadableError(line.number, 'List the sentences under it: no_items = "No items yet."')
    for row, children in _siblings(body):
        if children:
            raise ReadableError(children[0].number, "Nothing belongs indented under a sentence.")
        rcur = Cursor(row.tokens, row.number)
        key = rcur.name('Each line is `name = "the sentence"`.')
        rcur.expect("=", f'Write `{key} = "the sentence"`.')
        out.line(f"{key} = {expression(rcur)}", row.number)
        rcur.end("the sentence")
    out.dedent()


def _record(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    """`record Step` with typed fields under it: a value made of named parts, which can't be changed once made."""
    cur = Cursor(line.tokens, line.number)
    cur.take("record")
    name = cur.name("Name the record, e.g. `record Step`.")
    cur.end("the record's name")
    if not body:
        raise ReadableError(line.number, f"List the record's fields under it, e.g. `title: Text`.")
    rows = []
    defaulted = None
    for row, children in _siblings(body):
        if children:
            raise ReadableError(children[0].number, "Nothing belongs indented under a field.")
        rcur = Cursor(row.tokens, row.number)
        field = _new_name(rcur, "Each line is a field: `title: Text`.")
        rcur.expect(":", f"Give `{field}` a type, e.g. `{field}: Text`.")
        kind = []
        while not rcur.done() and not rcur.at("="):
            kind.append(rcur.peek().text)
            rcur.pos += 1
        if not kind:
            rcur.fail(f"Give `{field}` a type, e.g. `{field}: Text`.")
        default = expression(rcur) if rcur.take("=") else None
        rcur.end(f"the field `{field}`")
        if default is None and defaulted:
            raise ReadableError(row.number, f"`{field}` has no starting value, but `{defaulted}` above it does. "
                                            "Put the fields with a starting value last.")
        defaulted = defaulted or (field if default is not None else None)
        rows.append((f"{field}: {_type(kind)}" + (f" = {default}" if default is not None else ""), row.number))
    out.line("from dataclasses import dataclass", line.number)
    out.line("@dataclass(frozen=True)", line.number)
    out.line(f"class {name}:", line.number)
    out.indent()
    for text, number in rows:
        out.line(text, number)
    out.dedent()


def _table(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur = Cursor(line.tokens, line.number)
    cur.take("table")
    name = cur.name("Name the table, e.g. `table Photos`.")
    cur.end("the table's name")
    fields, sync, defaults = {}, {}, {}
    for row, children in _siblings(body):
        if children:
            raise ReadableError(children[0].number, "Nothing belongs indented under a field.")
        rcur = Cursor(row.tokens, row.number)
        field = _new_name(rcur, "Each line is a field: `room: Text`.")
        rcur.expect(":", f"Give `{field}` a type, e.g. `{field}: Text`.")
        kind = []
        while not rcur.done() and not rcur.at(",") and not rcur.at("="):
            kind.append(rcur.peek().text)
            rcur.pos += 1
        if rcur.take(","):
            rule = []
            while not rcur.done() and not rcur.at("="):
                rule.append(rcur.peek().text)
                rcur.pos += 1
            sync[field] = " ".join(rule).replace(" ,", ",")
        if rcur.take("="):
            defaults[field] = expression(rcur)
        rcur.end(f"the field `{field}`")
        fields[field] = " ".join(kind).replace(" / ", "/")
    if not fields:
        raise ReadableError(line.number, "List the table's fields under it, e.g. `room: Text`.")
    n = line.number
    out.line(f"class {name}:", n)
    out.indent()
    out.line(f"FIELDS = {fields!r}", n)
    out.line(f"SYNC = {sync!r}", n)
    out.line("DEFAULTS = {" + ", ".join(f"{k!r}: {v}" for k, v in defaults.items()) + "}", n)
    for method, args, effects in (("get", "key", TABLE_READ), ("where", "condition", TABLE_READ),
                                  ("add", "**values", TABLE_WRITE), ("update", "where, **values", TABLE_WRITE)):
        out.line("@staticmethod", n)
        out.line(f"@uses({', '.join(effects)})", n)
        out.line(f"def {method}({args}): ...", n)
    out.dedent()


def _page(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur, name, params = _header(line, "page")
    cur.end("the page's inputs")
    layout, show, buttons, extras = "Detail", None, [], []
    for row, children in _siblings(body):
        if not row.starts_with("show") and not _is_part(row):
            _no_children(children)
        if row.starts_with("layout", ":"):
            layout = safe_name(row.words()[2], row.number) if len(row.words()) == 3 else _fail(row, "Write `layout: Detail`.")
        elif row.starts_with("show"):
            if show is not None:
                raise ReadableError(row.number, "A page shows one thing. Put the rest under `when ready:`.")
            show = (row, children)
        elif row.starts_with("button"):
            buttons.append(_button(row))
        else:
            extras.append((row, children))
    if show is None:
        raise ReadableError(line.number, "A page needs a `show` line saying what it loads, with its loading, empty, fails and ready parts.")
    out.line(f"@page(template={layout})", line.number)
    out.line(f"def {name}({params}) -> View:", line.number)
    out.indent()
    _show(show[0], show[1], buttons, extras, out)
    out.dedent()


def _fail(row: Line, message: str):
    raise ReadableError(row.number, message)


STATES = (
    (("while", "loading", ":"), "Loading()"),
    (("if", "empty", ":"), "Empty()"),
    (("if", "it", "fails", ":"), "Failed(problem)"),
    (("when", "ready", ":"), "Ready(ready)"),
)


def _show(row: Line, children: list[Line], buttons, extras, out: Emitter) -> None:
    cur = Cursor(row.tokens, row.number)
    cur.take("show")
    loaded = expression(cur)
    cur.end("what the page shows")
    try:
        call = ast.parse(loaded, mode="eval").body
    except SyntaxError:
        cur.fail("WireWell couldn't understand what this page shows. Write it as a call, e.g. `show Surveys.get(survey)`.")
    if isinstance(call, ast.Call):
        args = ", ".join([ast.unparse(call.func), *(ast.unparse(a) for a in call.args),
                          *(ast.unparse(k) for k in call.keywords)])
    else:
        args = f"given, {loaded}"  # a plain value: worked out now, so anything it calls counts as running while the page shows
    out.line(f"match load({args}):", row.number)
    out.indent()
    seen = set()
    for state_row, state_children in _siblings(children):
        for phrase, case in STATES:
            if state_row.starts_with(*phrase):
                break
        else:
            raise ReadableError(state_row.number, "Under `show`, use: while loading:, if empty:, if it fails:, when ready:")
        if case in seen:
            raise ReadableError(state_row.number, "Each state appears once.")
        seen.add(case)
        parts = []
        inline = state_row.tokens[len(phrase):]
        if inline:
            parts.append((Line(state_row.number, state_row.indent, inline), []))
        parts += list(_siblings(state_children))
        if case == "Ready(ready)":
            parts += extras + buttons
        elif case == "Empty()":
            parts += buttons  # nothing loaded yet is when "Add" matters most
        if not parts:
            raise ReadableError(state_row.number, "Say what to show here, e.g. `message words.no_items`.")
        out.line(f"case {case}:", state_row.number)
        out.indent()
        if len(parts) == 1:
            _emit_part(parts[0], out, "return ", "")
        else:
            out.line("return kit.column(", state_row.number)
            out.indent()
            for part in parts:
                _emit_part(part, out, "", ",")
            out.dedent()
            out.line(")", state_row.number)
        out.dedent()
    out.dedent()


def _is_part(row: Line) -> bool:
    return not (row.starts_with("layout") or row.starts_with("button"))


def _emit_part(part, out: Emitter, before: str, after: str) -> None:
    """One kit part. Parts indented under it are handed to it as a list, after its other values:

        section "how", words.how_title          ->  kit.section('how', words.how_title, [
            steps ready.steps                   ->      kit.steps(ready.steps),
                                                ->  ])
    """
    if isinstance(part[0], str):  # a button, already compiled
        out.line(f"{before}{part[0]}{after}", part[1])
        return
    row, children = part
    kind, positional, named = _component(row)
    if not children:
        out.line(f"{before}kit.{kind}({', '.join(positional + named)}){after}", row.number)
        return
    out.line(f"{before}kit.{kind}({''.join(a + ', ' for a in positional)}[", row.number)
    out.indent()
    for child in _siblings(children):
        _emit_part(child, out, "", ",")
    out.dedent()
    out.line(f"]{''.join(', ' + a for a in named)}){after}", row.number)


def _component(row: Line) -> tuple[str, list[str], list[str]]:
    """`number words.cube, total_cube(survey)` -> ("number", ["words.cube", "total_cube(survey)"], []).

    Named values (`sunken: Yes`), `with Retry` and counts (`6 rows`) come back separately, since they go last."""
    cur = Cursor(row.tokens, row.number)
    kind = cur.name("Start with a kit part, e.g. `message words.no_items`.")
    positional: list[str] = []
    named: list[str] = []
    while not cur.done():
        tok, after = cur.peek(), cur.peek(1)
        if cur.take("with", "Retry"):
            named.append("retry=reload")
        elif tok.kind == "NUMBER" and after is not None and after.text in COUNT_WORDS and (cur.peek(2) is None or cur.peek(2).text == ","):
            cur.pos += 2
            named.append(f"{after.text}={tok.text}")
        elif tok.kind == "NAME" and after is not None and after.text == ":":
            cur.pos += 2
            named.append(f"{safe_name(tok.text, row.number)}={expression(cur)}")
        else:
            if named:
                cur.fail("Put named values (`name: value`) after the others.")
            positional.append(expression(cur))
        if not cur.take(","):
            break
    cur.end(f"the `{kind}` part")
    return kind, positional, named


def _button(row: Line) -> tuple[str, int]:
    cur = Cursor(row.tokens, row.number)
    cur.take("button")
    label = expression(cur)
    cur.expect("does", "Write `button words.submit does submit_survey(survey)`.")
    action = expression(cur)
    cur.end("the button")
    return f"kit.button({label}, on_tap=lambda: {action})", row.number


def _check(line: Line, body: list[Line], resolver: Resolver, out: Emitter) -> None:
    cur = Cursor(line.tokens, line.number)
    cur.take("check")
    tok = cur.peek()
    if tok is None or tok.kind != "STRING":
        cur.fail('Describe the check in quotes: check "a photo that fails to send stays on the device"')
    cur.pos += 1
    cur.end("the description")
    slug = re.sub(r"[^a-z0-9]+", "_", tok.text.lower()).strip("_") or "check"
    fakes: dict[str, list[str]] = {}
    steps: list[Line] = []
    for row, children in _siblings(body):
        if row.starts_with("pretend", "the", "person"):
            _no_children(children)
            answer = " ".join(row.words()[3:])
            if answer not in PERSON_ANSWERS:
                raise ReadableError(row.number, "Say what the person does: pretend the person approves (or: says no).")
            fakes.setdefault("person", []).append(answer)
        elif row.starts_with("pretend"):
            _no_children(children)
            words = row.words()
            if len(words) < 3 or row.tokens[1].kind != "NAME" or words[1] in RESERVED:
                raise ReadableError(row.number, "Say which system and what to pretend: pretend office_server fails once")
            fakes.setdefault(safe_name(words[1], row.number), []).append(" ".join(words[2:]))
        else:
            steps.append(row)
            steps.extend(children)
    out.line(f"def test_{slug}():", line.number)
    out.indent()
    out.line(repr(tok.text), line.number)
    if fakes:
        stand_ins = ", ".join(f"{k}={k}.fake({'; '.join(v)!r})" for k, v in fakes.items())
        out.line(f"with fakes({stand_ins}):", line.number)
        out.indent()
    if not steps:
        raise ReadableError(line.number, "A check needs steps and at least one `expect`.")
    _steps(steps, out, "check")
    if fakes:
        out.dedent()
    out.dedent()


PERSON_ANSWERS = ("approves", "says yes", "says no", "refuses")

COMPILERS = {"record": _record, "formula": _formula, "action": _action, "page": _page, "words": _words, "table": _table, "check": _check}


def exported_names(text: str) -> dict[str, str]:
    """Names a sheet offers to others, without compiling it: {name: kind}."""
    names = {}
    for match in re.finditer(r"^(record|formula|action|page|table|words)\s+([A-Za-z_]\w*)", text, flags=re.M):
        names[match.group(2)] = match.group(1)
    return names
