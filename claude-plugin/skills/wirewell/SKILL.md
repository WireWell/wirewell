---
name: wirewell
description: Write, change or fix code in a WireWell project (a folder with panel.ww and .ww sheets), or start one. Use whenever the task touches .ww files or the person asks for WireWell. Covers reading the project map first, writing readable sheets, passing ww check and ww test, never touching the owner's decisions, and finishing with ww report.
---

# Writing WireWell

WireWell is a language for people who don't write code. You write it; they read it. The rules are enforced by
`ww check` (before anything runs) and again by the runtime (while it runs). Your job is to write sheets that pass
both, in the readable syntax, without going around either.

If `ww` isn't installed: `pip install "git+https://github.com/WireWell/wirewell#subdirectory=checker"` (Python 3.12+).
To start a new project: `ww init <folder>`. It already passes inspection; build from it.

## The loop, every time

1. **Read the map first:** `ww context`. It lists the layers, the breakers, every sheet's purpose, the shared
   formulas and the kit parts. Reuse what's there. Never write a second copy of a formula (`#COPY!`), and never
   guess a kit part's name.
2. **Write readable sheets.** Each starts with `about "..."`. Put each sheet in the layer its job belongs to
   (`ww context` shows the order; a sheet may only `use` layers before it).
3. **`ww check`** until it says `no problems found`. Every problem names the line and gives a `Fix:`. Follow the
   fix. Don't weaken the code to silence a rule. Examples: don't swap a named problem for `anything`, don't drop
   `ask a person to confirm`, and don't move code into a folder the rule doesn't watch.
4. **`ww test`** until every check passes. Each action, and each shared formula, needs a `check` in a sheet ending
   in `_test.ww`. Every system a check reaches needs a `pretend` line.
5. **`ww report --out wirewell-report.md`** and give the owner that page. If you open a pull request, paste it
   into the description. It says what was inspected, which checks passed, what the app may do and what reaches the
   outside world, so the owner can say yes without reading code.

Done means: `ww check` finds no problems, `ww test` passes, and `ww report` says **Ready**. If it says Not ready,
you're not done; say so plainly and say why.

## The owner's decisions: never yours

These belong to the person who owns the project. Don't change them, even if a check would pass:

- **`panel.ww`**: breakers, addresses, the owner, layer order. A breaker is OFF until the owner turns it on with
  a reason. If the work needs one ON, stop and ask the owner. Don't edit it.
- **Files listed under `only people change:`** in the panel (`#PROTECTED!`).
- **`ask the owner "..."`**: when you don't know something only a person knows (an address, a price, which
  account), write `ask the owner "the question"` instead of guessing. Never answer one yourself. `ww run` refuses
  to start until the owner has.
- **Approval:** money and outside messages need `ask a person to confirm plan` with the exact plan being sent.
  Don't change the plan after it's confirmed; the runtime refuses that.

## Readable syntax: the short version

The full reference is `docs/GRAMMAR.md` in https://github.com/WireWell/wirewell. To see what a sheet
compiles to: `ww python <sheet>`.

```
about "Send a survey's photos to the office, keeping any that fail."

use Photos, office_server

action send_one(photo: Photo)
    touches: internet, device storage
    one at a time per survey
    only once per photo

    try for up to 60 seconds
        let receipt = office_server.upload(photo)
    if it fails with Timeout, Offline
        stop

    update Photos set sent = Yes where id = photo.id
```

- **Values:** `let x = ...` makes a value, which can't be changed afterwards. Compare with `=` and `<>`, never
  `==`. Join text with `&`. `Yes`/`No`. `missing` (no value) and `blank` (empty text) are different.
- **`formula`** calculates and never changes anything. **`action`** does things and lists everything it uses
  on a `touches:` line: internet, device storage, files, database, bank, money, customer email, email, text
  messages, messages, clock, or a table or connector name. Add `(read)` when it only reads.
- **Anything that talks to another system** goes inside `try for up to N seconds`, followed by
  `if it fails with <named problems>`. The problems are Timeout, Offline, Rejected, WrongValue and UnitMismatch.
- **Saving, paying or sending** needs `only once per <thing>`, so a retry can't do it twice.
- **Tables:** `Photos where sent = No and room = "Hall"`, `update Photos set ... where ...` (`where` is
  required), `add to Photos (field: value)`.
- **Records and lists:** `record Step` with typed fields (`title: Text`, `steps: List of Step`); make one with
  `Step("Plan")`. Lists are `["a", "b"]`. Text over several lines is `LINES("first", "    second")`. Anything inside
  `( )` or `[ ]` may continue on the next lines.
- **Money:** use `Money` fields and `MONEY("12.50")` / `CENTS(1250)`, never plain numbers, for amounts. Write
  every rounding with its way in words: `ROUND(fee, 2, "halves to even")`. A fraction of a cent can't be saved or
  shown, so round after multiplying by a rate and after dividing.
- **Text:** `FIND`, `SEARCH`, `CONTAINS`, `STARTS_WITH`, `ENDS_WITH`, `SUBSTITUTE`, `SPLIT`, `JOIN`, and
  `PARTS(line, "{day:digits}/{month:digits} {merchant} {amount:money}")` (missing if the line doesn't fit).
- **Words:** every sentence a person reads lives in a `words` sheet. Pages use `words.<name>` (`#WORDS!`).
- **Pages:** `show` loads one thing and handles all four states: `while loading:`, `if empty:`, `if it fails:`,
  `when ready:`. Parts indented under a part are handed to it as a list. Buttons use `does`, and a page never
  saves, pays or sends while it shows. `ww serve` shows the pages as phone and web screens for the owner to try.
- **Checks:**

  ```
  check "a photo that fails to send stays on the device"
      pretend Photos has 2 unsent photos for survey 7
      pretend office_server fails once

      send_photos(7)

      expect COUNT(Photos where survey = 7 and sent = No) = 1
  ```

  Pretend phrases: `has N [un]flag nouns for <field> <value>`, `is empty`, `works`, `fails once/twice/always [with X]`,
  `is offline`, `returns <value>`, `the person approves`, `the person says no`.

## Not allowed (the checker and the runtime both refuse)

- Names starting with `__`.
- Imports from outside the project.
- `getattr`, `eval`, `exec`, `open` and similar.
- `global`.
- Changing another sheet's names.
- Leaving from a `finally` block.
- `http` anywhere but a connector, or a full web address written in a connector. Addresses go in the panel, and
  the owner sets them.

Connectors (the sheets that talk to outside services) are written in Python syntax with `@uses(...)` effects; see
the Connectors section of `docs/GRAMMAR.md`. An email connector must say `SendExternal`, and a payment connector
must say `MoveMoney`.

## Talking to the owner

Write for someone who doesn't code. Say what changed, in a sentence or two, and hand them the report. Don't
paste code at them unless they ask. When a rule stops you, tell them which one and what it protects, in plain
words. Example: "WireWell won't let this send email until you turn on the email breaker in the panel."
