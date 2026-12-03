# SPDX-License-Identifier: Apache-2.0
"""Pages as real screens: the same View tree `ww show` draws as text, drawn as HTML for a phone or a browser.

Phone first: one column, big tap targets, readable without zooming. On a wider screen the same page gets more
room, and lists spread into a grid. Every value is escaped: nothing a record holds can become part of the page.

Buttons are numbered in the order they appear, exactly as `ww show --tap` numbers them, and carry their label
too, so a tap on a screen that has since changed is caught instead of pressing a different button.
"""

from __future__ import annotations

import dataclasses
import html
import re

from wirewell.runtime.pages import View, reload
from wirewell.runtime.values import as_text

# Other names projects use for the same parts.
ALIASES = {"skeleton": "placeholder", "empty_state": "message", "error_state": "problem", "photo_grid": "photos",
           "stack": "column", "error": "problem"}


def e(value) -> str:
    return html.escape(value, quote=True)


def words_of(value) -> str:
    """A value as a person reads it. Missing is shown as a dash rather than stopping the page."""
    if value is None:
        return "–"
    if isinstance(value, (list, tuple)):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    return as_text(value)


def page_title(name: str) -> str:
    """`JobList` -> "Job list", `send_photos` -> "Send photos"."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").strip()
    return spaced[:1].upper() + spaced[1:].lower() if spaced else name


def fields_of(value) -> dict | None:
    """A record's fields, in order, without its id. None if it isn't a record."""
    fields = getattr(value, "fields", None)
    if callable(fields):
        found = fields()
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        found = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    elif isinstance(value, dict):
        found = dict(value)
    else:
        return None
    return {k: v for k, v in found.items() if k != "id"}


class Drawing:
    """One page drawn as HTML. `buttons` keeps each button's label, in tap order."""

    def __init__(self, tap_form=None):
        # tap_form(number, label, html_label) -> the button's HTML; None draws buttons that can't be pressed
        self.tap_form = tap_form
        self.buttons: list[str] = []

    def draw(self, value) -> str:
        if isinstance(value, View):
            return self.part(value)
        if isinstance(value, (list, tuple)):
            return self.items(value)
        fields = fields_of(value)
        if fields is not None:
            return self.record(fields)
        return f'<p class="ww-text">{e(words_of(value))}</p>'

    def children(self, values) -> str:
        out = []
        for value in values:
            if isinstance(value, (list, tuple)) and all(isinstance(v, View) for v in value):
                out += [self.draw(v) for v in value]  # parts inside parts arrive as one list
            else:
                out.append(self.draw(value))
        return "".join(out)

    # ------------------------------------------------------------------ the parts every kit has

    def part(self, v: View) -> str:
        kind = ALIASES.get(v.kind, v.kind)
        draw = getattr(self, f"p_{kind}", None)
        return draw(v) if draw else self.p_other(v)

    def p_column(self, v):
        return f'<div class="ww-column">{self.children(v.args)}</div>'

    def p_row(self, v):
        return f'<div class="ww-row">{self.children(v.args)}</div>'

    def p_button_row(self, v):
        return self.p_row(v)

    def p_placeholder(self, v):
        rows = v.props.get("rows", v.args[0] if v.args and isinstance(v.args[0], int) else 3)
        rows = max(1, min(int(rows), 12))
        bars = "".join('<span class="ww-bar"></span>' for _ in range(rows))
        return f'<div class="ww-placeholder" role="status" aria-label="Loading">{bars}</div>'

    def p_message(self, v):
        return f'<div class="ww-message"><p>{self.inline(v.args)}</p>{self.children(self.parts(v.args))}</div>'

    def p_problem(self, v):
        retry = ""
        if v.props.get("retry") is reload:
            retry = '<p><a class="ww-btn ww-btn-quiet" href="" data-retry>Try again</a></p>'
        return f'<div class="ww-problem" role="alert"><p>{self.inline(v.args)}</p>{retry}</div>'

    def p_text(self, v):
        return f'<p class="ww-text">{self.inline(v.args)}</p>'

    def p_heading(self, v):
        return f'<h2 class="ww-heading">{self.inline(v.args)}</h2>'

    def p_title(self, v):
        return self.p_heading(v)

    def p_number(self, v):
        simple = [a for a in v.args if not isinstance(a, (View, list, tuple))]
        label, value = (simple[0], simple[1]) if len(simple) >= 2 else (None, simple[0] if simple else None)
        label = v.props.get("label", label)
        value = v.props.get("value", value)
        shown = f'<span class="ww-number-label">{e(words_of(label))}</span>' if label is not None else ""
        return f'<div class="ww-number">{shown}<span class="ww-number-value">{e(words_of(value))}</span></div>'

    def p_button(self, v):
        label = words_of(v.args[0]) if v.args else "Go"
        self.buttons.append(label)
        number = len(self.buttons)
        if self.tap_form is None or not callable(v.props.get("on_tap")):
            return f'<button class="ww-btn" type="button" disabled>{e(label)}</button>'
        return self.tap_form(number, label, e(label))

    def p_list(self, v):
        return self.items(self.flat(v.args))

    def p_photos(self, v):
        items = self.flat(v.args)
        if not items:
            return ""
        tiles = "".join(f'<li class="ww-tile">{self.record_lines(fields_of(i)) if fields_of(i) is not None else e(words_of(i))}</li>'
                        for i in items)
        return f'<ul class="ww-tiles">{tiles}</ul>'

    def p_section(self, v):
        simple = [a for a in v.args if isinstance(a, str)]
        title = simple[1] if len(simple) >= 2 else (simple[0] if simple else None)
        anchor = simple[0] if len(simple) >= 2 else None
        rest = [a for a in v.args if not isinstance(a, str)]
        sunken = " ww-sunken" if v.props.get("sunken") else ""
        head = f"<h2>{e(title)}</h2>" if title else ""
        ident = f' id="{e(anchor)}"' if anchor and re.fullmatch(r"[A-Za-z][\w-]*", anchor) else ""
        return f'<section class="ww-section{sunken}"{ident}>{head}{self.children(rest)}</section>'

    def p_card(self, v):
        return self.p_other(v, kind_class="ww-card")

    def p_status_card(self, v):
        return self.p_other(v, kind_class="ww-card")

    def p_other(self, v: View, kind_class: str = "ww-part"):
        """A part this drawing doesn't know by name: its words, its fields, then whatever is inside it."""
        simple = [a for a in v.args if not isinstance(a, (View, list, tuple))]
        inside = [a for a in v.args if isinstance(a, (View, list, tuple))]
        props = {k: x for k, x in v.props.items() if not callable(x) and x is not reload and not isinstance(x, View)}
        head = f'<p class="ww-text">{self.inline(simple)}</p>' if simple else ""
        title = props.pop("title", None)
        top = f"<h3>{e(words_of(title))}</h3>" if title is not None else ""
        body = self.record_lines(props) if props else ""
        nested = [x for x in v.props.values() if isinstance(x, View)]
        return (f'<div class="{kind_class}" data-part="{e(v.kind)}">{top}{head}{body}'
                f'{self.children(inside)}{self.children(nested)}</div>')

    # ------------------------------------------------------------------ values

    def inline(self, args) -> str:
        return " ".join(e(words_of(a)) for a in args if not isinstance(a, (View, list, tuple)))

    @staticmethod
    def parts(args) -> list:
        return [a for a in args if isinstance(a, (View, list, tuple))]

    @staticmethod
    def flat(args) -> list:
        out = []
        for a in args:
            out += list(a) if isinstance(a, (list, tuple)) else [a]
        return out

    def items(self, values) -> str:
        if not values:
            return ""
        if all(isinstance(v, View) for v in values):
            return self.children(values)
        rows = []
        for value in values:
            fields = fields_of(value)
            if isinstance(value, View):
                rows.append(f"<li>{self.part(value)}</li>")
            elif fields is not None:
                rows.append(f'<li class="ww-card">{self.record_lines(fields)}</li>')
            else:
                rows.append(f'<li class="ww-card"><p class="ww-text">{e(words_of(value))}</p></li>')
        return f'<ul class="ww-list">{"".join(rows)}</ul>'

    def record(self, fields: dict) -> str:
        return f'<div class="ww-card">{self.record_lines(fields)}</div>'

    @staticmethod
    def record_lines(fields: dict) -> str:
        lines = "".join(f"<div><dt>{e(page_title(k))}</dt><dd>{e(words_of(v))}</dd></div>" for k, v in fields.items())
        return f'<dl class="ww-fields">{lines}</dl>'


def plan_html(plan) -> str:
    """What a person is asked to approve, field by field: the exact values that will be sent or saved."""
    if isinstance(plan, (list, tuple)):
        if not plan:
            return '<p class="ww-text">(nothing)</p>'
        return "<ol class=\"ww-plan\">" + "".join(f"<li>{plan_html(p)}</li>" for p in plan) + "</ol>"
    fields = fields_of(plan)
    if fields is not None:
        everything = getattr(plan, "fields", None)
        shown = everything() if callable(everything) else fields  # the person sees every field, id included
        return Drawing.record_lines(dict(shown))
    return f'<p class="ww-plan-value">{e(words_of(plan))}</p>'


STYLE = """
:root { color-scheme: light dark; --bg: #f6f7f9; --card: #fff; --ink: #16181d; --muted: #5b6270; --line: #dfe3ea;
  --accent: #1f5fd6; --accent-ink: #fff; --bad: #b42318; --bad-bg: #fdecea; --radius: 14px; }
@media (prefers-color-scheme: dark) { :root { --bg: #111317; --card: #1b1e24; --ink: #eef0f4; --muted: #a3aab7;
  --line: #2c313a; --accent: #7aa7ff; --accent-ink: #0b1220; --bad: #ff8a80; --bad-bg: #3a1d1b; } }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.45 system-ui, -apple-system, "Segoe UI",
  Roboto, sans-serif; }
.ww-bar-top { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 12px;
  padding: max(12px, env(safe-area-inset-top)) 16px 12px; background: var(--card); border-bottom: 1px solid var(--line); }
.ww-bar-top h1 { margin: 0; font-size: 19px; font-weight: 650; flex: 1; }
.ww-bar-top a { color: var(--accent); text-decoration: none; font-size: 15px; }
main { max-width: 640px; margin: 0 auto; padding: 16px 16px max(32px, env(safe-area-inset-bottom)); }
@media (min-width: 900px) { main { max-width: 960px; padding: 28px 32px 48px; }
  .ww-list, .ww-tiles { grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); } }
.ww-column { display: grid; gap: 14px; }
.ww-row { display: flex; flex-wrap: wrap; gap: 10px; }
.ww-text { margin: 0; }
.ww-heading, .ww-section h2 { font-size: 20px; margin: 4px 0 8px; }
.ww-section { display: grid; gap: 12px; padding: 4px 0; }
.ww-sunken { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); padding: 16px; }
.ww-card, .ww-part { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 16px; }
.ww-card h3 { margin: 0 0 6px; font-size: 17px; }
.ww-list, .ww-tiles { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.ww-tiles { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
.ww-tile { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); padding: 12px;
  min-height: 110px; font-size: 15px; }
.ww-fields { margin: 0; display: grid; gap: 4px; }
.ww-fields div { display: flex; justify-content: space-between; gap: 12px; }
.ww-fields dt { color: var(--muted); }
.ww-fields dd { margin: 0; text-align: right; font-weight: 550; overflow-wrap: anywhere; }
.ww-number { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 16px;
  display: grid; }
.ww-number-label { color: var(--muted); font-size: 15px; }
.ww-number-value { font-size: 32px; font-weight: 700; }
.ww-message { text-align: center; color: var(--muted); padding: 48px 12px; }
.ww-problem { background: var(--bad-bg); color: var(--bad); border-radius: var(--radius); padding: 16px; }
.ww-problem p { margin: 0 0 8px; } .ww-problem p:last-child { margin: 0; }
.ww-placeholder { display: grid; gap: 10px; }
.ww-bar { display: block; height: 52px; border-radius: var(--radius); background: linear-gradient(90deg, var(--line),
  var(--card), var(--line)); background-size: 200% 100%; animation: ww-shine 1.4s ease-in-out infinite; }
@keyframes ww-shine { from { background-position: 100% 0; } to { background-position: -100% 0; } }
@media (prefers-reduced-motion: reduce) { .ww-bar { animation: none; } }
form.ww-tap { margin: 0; display: contents; }
.ww-btn { appearance: none; display: inline-flex; align-items: center; justify-content: center; min-height: 48px;
  padding: 0 20px; border: 0; border-radius: 12px; background: var(--accent); color: var(--accent-ink); font: inherit;
  font-weight: 600; text-decoration: none; cursor: pointer; width: 100%; }
@media (min-width: 900px) { .ww-btn { width: auto; } }
.ww-btn:disabled { opacity: .55; cursor: default; }
.ww-btn-quiet { background: transparent; color: inherit; border: 1.5px solid currentColor; width: auto; }
.ww-btn:focus-visible, a:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
.ww-notice { background: var(--card); border: 1px solid var(--line); border-left: 5px solid var(--accent);
  border-radius: var(--radius); padding: 12px 16px; margin-bottom: 16px; }
.ww-notice.bad { border-left-color: var(--bad); }
.ww-notice p { margin: 0; }
.ww-ask h2 { margin-top: 0; }
.ww-answer { display: grid; gap: 10px; margin-top: 16px; }
.ww-answer .ww-btn { width: 100%; }
@media (min-width: 900px) { .ww-answer { display: flex; } .ww-answer .ww-btn { width: auto; } }
.ww-plan { margin: 0; padding-left: 20px; display: grid; gap: 8px; }
.ww-plan-value { font-size: 20px; font-weight: 650; margin: 0; }
.ww-index { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.ww-index form { display: grid; gap: 10px; }
.ww-index label { display: grid; gap: 4px; color: var(--muted); font-size: 15px; }
.ww-index input { font: inherit; padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px;
  background: var(--bg); color: var(--ink); min-height: 44px; }
.ww-muted { color: var(--muted); font-size: 15px; }
"""
