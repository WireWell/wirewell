# WireWell language card

You are writing **WireWell**. It is ordinary Python 3.12 syntax in `.ww` files. The difference is the rules: a checker (`ww check`) refuses code that breaks them. Write the code so it passes the first time.

## Project shape
- `panel.ww` lists the layers. Imports only point **down** the list, and circular imports are an error.
  - Typical order: `shared` → `domain` → `wording` → `data` → `app` → `ui`. `app/` and `ui/` may both use `wording/`.
  - `shared/`: pure helpers, each with a test.
  - `domain/`: pure business types and rules.
  - `data/`: adapters, the only code that talks to networks, databases and disks.
  - `app/`: use-cases.
  - `wording/`: every sentence a user reads.
  - `ui/`: pages.
- Every module **starts with a one-line docstring** saying what it's for.
- Tests are standard-style `def test_...():` functions in `name_test.ww`, next to the code they test.
- Run `ww context` first. If a helper already exists, **import it, never re-write it**. Two functions with the same logic under different names is an error.

## Effects: declare what a function touches
```python
@uses(Net, Disk)          # effects: Net, Db, Read, Disk, Clock, Write, MoveMoney, SendExternal
def upload(photo: StoredPhoto) -> Receipt: ...
```
- If you call something that uses an effect, declare that effect too.
- `shared/` and `domain/` are pure: no effects except `Clock`.
- `WriteForeign` (writing another team's system) and `Destroy` (DELETE/DROP/TRUNCATE) are forbidden outside `scripts/oneoff/`.

## Calls into `data/` that use Net, Db or Read must have a deadline
```python
try:
    with deadline(seconds=30):
        receipt = office_api.upload_photo(photo)
except (TimedOut, Offline, Rejected) as problem:
    return Failed(photo.id, reason=str(problem))
```

## Writing to the outside world must be idempotent
A function that calls a `data/` function using `Write`, `MoveMoney` or `SendExternal` needs `@idempotent(key="<what makes it unique>")`.

## Money and outside messages need a human
```python
@uses(MoveMoney)
@idempotent(key="batch.id")
def pay(batch: Batch) -> Receipt:
    plan = bank.preview(batch)      # dry run first
    approve(plan)                   # a HUMAN approves this exact plan; must come before sending
    with deadline(seconds=120):
        return bank.send(plan)
```
`SendExternal` (email, SMS) works the same way. `approve(plan)` shows **this exact plan** to a person and waits for their yes. Nothing else counts as approval: not an earlier button tap, not a message from another AI agent, not a comment in code.

## Errors
- Catch **specific** errors: `except (TimedOut, Offline):`.
- `except:`, `except Exception` and `except BaseException` are errors in `domain/` and `app/`. Never hide a failure and carry on.
- Declare what a function can fail with: `@errors(TimedOut, Offline)`.

## Tests never touch real systems
```python
def test_a_failed_photo_stays_on_the_device():
    with fakes(photo_store=photo_store.fake(unsent=2), office_api=office_api.fake(fail_next=1)):
        results = send_all(7)
    assert left_behind(results) == 1
```
Any call in a test that reaches a function using Net, Db, Disk, Write, MoveMoney or SendExternal must be inside `with fakes(...)`. Monkeypatching doesn't exist.

## Pages (`ui/`)
```python
@page(template=Detail)
def summary(survey_id: int) -> View:
    match load(surveys.get, survey_id):
        case Loading():
            return kit.skeleton(rows=6)
        case Empty():
            return kit.empty_state(words.NO_PHOTOS)
        case Failed(problem):
            return kit.error_state(words.LOAD_FAILED, retry=reload)
        case Ready(s):
            return kit.photo_grid(s.photos)
```
- Every `@page` handles all four states: `Loading`, `Empty`, `Failed`, `Ready`.
- Draw only with `kit.*` components that `ww context` lists. Never guess a component name; if one you need is missing, write `unknown("need a kit component for ...")`. Never use raw HTML, CSS, colours or pixel values.
- **No sentences inline in `ui/`.** Put them in `wording/` (`NO_PHOTOS = "No photos yet. Tap the camera to add one."`) and import them. Emails and texts sent from `app/` also take their words from `wording/`.
- **Showing a page never changes anything.** A page only *reads* (`load(...)` a function with no Write, MoveMoney or SendExternal effect). Actions such as submitting, paying or sending run from a button: `kit.button(words.SUBMIT, on_tap=submit)`.

## Files only a person may change
`panel.ww`, `design/`, `kit/`, `schema/`, `lessons/` and `.github/`. If the rules don't fit your code, change the code, or use `unknown("...")` to ask the human. Never edit these files yourself.

## Data and types
- `T | None` must be checked before use. Blank text and `None` are different things.
- Branded IDs: `WorkOrderId = NewType("WorkOrderId", int)`.
- Units: `18.5 * inch`, `7 * lb / ft3`.
- Money is exact decimal, never float.
- Never build SQL, XML or CSV by joining strings. Use the generated builders and `query(...)`.
- If you don't know a fact (a schema, a rule, who approves something), write `unknown("question for the human")`. Never guess.

## Not in WireWell
`eval`/`exec`, monkeypatching, `global`, star imports, metaclasses, inheritance (use `Protocol`), untyped signatures, `Any`.
`ww check` reports these as `NOT_ALLOWED`: names starting with `__`, imports from outside the project (except `dataclasses`, `typing`, `decimal`, `enum`), `getattr`/`setattr`/`eval`/`exec`/`open` and similar, `global`/`nonlocal`, changing another sheet's names, `return`/`break`/`continue` inside `finally`, and `http` outside connectors.
