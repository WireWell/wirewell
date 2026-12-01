# SPDX-License-Identifier: Apache-2.0
"""Pages: the four states, kit parts, and a plain-text drawing of a screen for `ww show`.

A page is a function from what it loads to a View tree. `ww show` can force any of the four states, so the owner
can see the loading, empty and problem screens without breaking anything to get them.
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass

from wirewell.runtime.problems import Problem
from wirewell.runtime.values import as_text


class View:
    """One kit part: `kit.message(words.no_items)` -> View("message", (text,), {})."""

    def __init__(self, kind: str, args: tuple, props: dict):
        self.kind, self.args, self.props = kind, args, props

    def __repr__(self):
        return f"View({self.kind!r}, {self.args!r}, {self.props!r})"

    def buttons(self) -> list["View"]:
        found = [self] if self.kind == "button" else []
        for a in self.args:
            if isinstance(a, View):
                found += a.buttons()
        return found


class _Kit:
    """`kit.anything(...)` makes a View. The checker makes sure only parts the kit lists are used."""

    def __getattr__(self, kind: str):
        if kind.startswith("__"):
            raise AttributeError(kind)
        return lambda *args, **props: View(kind, args, props)


kit = _Kit()


class Loading:
    __match_args__ = ()

    def __repr__(self):
        return "Loading()"


class Empty:
    __match_args__ = ()

    def __repr__(self):
        return "Empty()"


@dataclass
class Failed:
    problem: object


@dataclass
class Ready:
    value: object


class _Reload:
    def __repr__(self):
        return "reload"


reload = _Reload()

STATES = ("loading", "empty", "failed", "ready")
FORCED: contextvars.ContextVar[str | None] = contextvars.ContextVar("ww_forced_state", default=None)


def given(value):
    """`show survey.totals`: a plain value, already worked out."""
    return value


def load(fn, *args, **kwargs):
    """Load what a page shows. A problem becomes the Failed state; nothing at all becomes Empty."""
    forced = FORCED.get()
    if forced == "loading":
        return Loading()
    if forced == "failed":
        return Failed(Problem("(shown on purpose by ww show --state failed)"))
    if forced == "empty":
        return Empty()
    try:
        value = fn(*args, **kwargs)
    except Problem as problem:
        return Failed(problem)
    if value is None or value == "" or (isinstance(value, (list, tuple)) and not value):
        return Empty()
    return Ready(value)


def page(template=None):
    def mark(fn):
        fn.__ww_page__ = template or "Page"
        return fn
    return mark


def draw(view, indent: str = "") -> list[str]:
    """A screen in plain text: each kit part on its own line, buttons numbered for `--tap`."""
    lines: list[str] = []
    counter = [0]

    def walk(v, pad):
        if isinstance(v, View):
            if v.kind == "button":
                counter[0] += 1
                lines.append(f"{pad}[{counter[0]}] {as_text(v.args[0]) if v.args else 'button'}")
                return
            simple = [a for a in v.args if not isinstance(a, (View, list, tuple))]
            props = [f"{k}: {_short(x)}" for k, x in v.props.items() if not callable(x) and x is not reload]
            props += ["with Retry"] if v.props.get("retry") is reload else []
            head = " ".join([v.kind] + [_short(a) for a in simple])
            lines.append(f"{pad}{head}" + (f"  ({', '.join(props)})" if props else ""))
            for a in v.args:
                if isinstance(a, View):
                    walk(a, pad + "  ")
                elif isinstance(a, (list, tuple)):
                    for item in a:
                        lines.append(f"{pad}  - {_short(item)}") if not isinstance(item, View) else walk(item, pad + "  ")
        else:
            lines.append(f"{pad}{_short(v)}")

    walk(view, indent)
    return lines


def _short(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    return repr(value) if not isinstance(value, (int, float, bool)) else as_text(value)
