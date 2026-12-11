# Running WireWell

`ww check` proves the rules hold in the code. The runtime runs the code, and **enforces the same rules again while it runs**, so a gap in the checker can't turn into a real payment or a test that posts real data.

```
ww test                         run the project's checks against stand-ins
ww report                       one plain page for the owner (add --out report.md to save it)
ww run send_photos 7            run one action
ww show Summary 7               draw one page as text
ww show Summary 7 --state empty     ...in any of its four states
ww show Summary 7 --tap 1       press button [1], then draw the page again
ww serve                        open the pages as phone and web screens
ww serve --phone                ...and let phones on the same Wi-Fi open them too
```

Each command takes `--project <folder>` (`ww test`, `ww report` and `ww serve` take the folder directly); the default is the current folder.

## Nothing runs with a known problem

`ww run`, `ww show` and `ww serve` first run `ww check`. If there are any findings, nothing runs. Then they look for `ask the owner "..."` questions; if any are open, nothing runs until the owner answers them in the code. `ww test` runs checks either way, so you can see which checks fail while fixing.

## The owner's report

`ww report` writes one page in Markdown for the person who owns the project, so they can say yes to a change without reading code:

- **Ready or not ready, and why:** it's ready only when the project passes inspection, every check passes and no `ask the owner` question is open.
- **Inspection:** any problems, with their line.
- **Checks:** each one, passed or failed. They aren't run while inspection finds problems.
- **What it may do:** every breaker and the owner's reason for each one that's ON.
- **What reaches the outside world:** each action and connector that uses the internet, storage, money or messages, and which ones need a person's approval first.
- **Questions for the owner:** each `ask the owner` still open.

It exits with 0 when ready and 1 when not. Paste it into a pull request so the change carries its own evidence.

## Phone and web screens

`ww serve` opens the project's pages in a browser, drawn for a phone first: one column, big buttons, readable without zooming. On a wider screen the same page gets more room and lists spread into a grid. It runs in the same runtime as `ww run`, so every guardrail still holds:

- **Inspection first:** nothing shows until the project passes `ww check` with every `ask the owner` answered. When a sheet changes, it's inspected again before the next page shows.
- **Taps:** a button runs its action only when tapped, and only if the screen still shows that same button. If the page changed first, nothing runs and the new screen shows.
- **Asking a person:** `ask a person to confirm plan` shows the exact plan, field by field, with **Yes, go ahead** and **No**. Only an answer to that question counts. With no answer within ten minutes, the answer is no.
- **One at a time:** one action runs at a time. While it waits for a yes, pages say they're busy rather than run alongside it.
- **Who can use it:** the address `ww serve` prints has a key in it, made fresh each run. Without the key, nothing shows. Taps and answers sent from other websites are ignored. It listens only on this computer unless you add `--phone`. Then anyone on the same Wi-Fi with the address can use the screens while it runs, so share it only with people who may. Anyone who can use your computer, including an AI agent running there, can open that address too.
- **Previews:** **Phone and web, every state** on the first screen shows a page in all four states, at phone and web sizes, with buttons off. Add `?state=empty` (or `loading`, `failed`) to a page's address to see one state.

Phones open the screens in their browser. Adding one to the home screen gives it an icon and a full-screen window. These screens need the computer running `ww serve` to be on: there's no app-store app yet.

## Calling a project from Python

An existing Python program can move to WireWell one piece at a time: put the rules in a project, and call them.

```python
import wirewell

with wirewell.load("path/to/fees") as fees:
    fee = fees.fee_for(wirewell.CENTS(123456), 275)   # or wirewell.Money("1234.56")
    print(fee.cents)                                  # 3395
```

- `load` inspects the project first. One with findings, or with `ask the owner` questions still open, raises `wirewell.NotReady`, exactly as `ww run` refuses.
- Formulas and actions are attributes. Each call runs in the same runtime as `ww run`, so the guardrails hold: breakers, `only once`, time limits, and the rule that tables and connectors are real here (calls are live, not checks).
- There's no person to ask from Python, so an action that reaches `ask a person to confirm` is refused (`NotApproved`).
- Guardrail refusals derive from `BaseException`, so `except Exception` won't swallow them by accident.
- The project's sheet folders load as Python modules while it's open. If your program already has a module with the same name as one of the project's folders (say, `rules`), loading refuses and says which; rename the folder.

## What each line does when it runs

| Line | At run time |
|---|---|
| `touches: internet, money` | Recorded. Connector calls are where the guardrails act (below). |
| `try for up to 30 seconds` | Connectors give up in time: `http` uses what's left as its timeout and raises `Timeout`. Work that already finished is never turned into a `Timeout` afterwards, since a retry could then repeat it. |
| `if it fails with Timeout, Offline` | Catches those problems by name. `anything` catches every problem, but never a guardrail. |
| `only once per photo` | Once it finishes for that photo, running it again does nothing. Remembered in `.ww-data/once.json`, so it holds across runs. It doesn't count as finished if it failed, stopped after `if it fails with`, or the person said no, so it can be tried again. Records need an `id` so it can tell them apart. |
| `one at a time per survey` | A second run for the same survey waits for the first. On one device, a second `ww run` or `ww show` on the same project waits for the first to finish, so two runs never save over each other. |
| `ask a person to confirm plan` | Shows the plan and waits for a typed `yes`. A no stops the whole action, quietly. With no one at the keyboard, the answer is no. |
| `tell the owner ...` | Printed, and kept in `.ww-data/owner.txt`. |
| `ask the owner "..."` | Stops the program: the owner hasn't answered yet. |
| `table Photos` | Records kept on the device in `.ww-data/tables/Photos.json`, replaced whole on each save so a file is never half-written. Each field's type is checked on every save. |
| `Photos where sent = No` | The matching records, as a list worked out now. |
| `COUNT(Photos)`, `for each p in Photos` | A whole table counts and loops as all its records. |
| `18.5 inches` | A number with its unit. Inches add to feet (converted); `cubic feet × pounds per cubic foot` gives pounds; inches plus pounds is an error. |
| `"Total: " & n` | Text as a spreadsheet shows it: `2` not `2.0`, `Yes` not `True`. Joining a missing value is an error, so check `is missing` first. |
| `ROUND`, `SUM`, `IF`, ... | Spreadsheet functions. `ROUND` rounds halves away from zero, as spreadsheets do, unless it says another way in words (`docs/GRAMMAR.md`, Money). |
| `MONEY("12.50")`, `fee.cents` | Exact money: no float inside. A fraction of a cent can't be saved, shown, sent, approved or turned into cents until it's rounded. |

## Guardrails that hold while running

These can't be caught by the program, not even with `anything`:

- **Approval:** a connector that moves money or sends messages outside (`@uses(MoveMoney)`, `@uses(SendExternal)`) refuses unless, during this action, a person approved **every value being sent**, exactly as they saw it. Approving one plan and sending another is refused, and so is approving "pay 5 dollars" and also sending 999999 alongside it, or changing the plan after the person said yes.
- **Breakers:** if the panel has the breaker OFF, a connector that does that thing refuses, even if someone runs the code without checking it first. A panel with no breaker lines leaves them all OFF.
- **Checks can't reach real systems:** during `ww test`, a connector or table without a `pretend` refuses (`This check reached the real bank.preview()`). So does `http`.
- **No back doors:** a sheet can't reach a function's unguarded insides, import anything outside the project, look things up by name (`getattr`, `eval`), or leave from a `finally` block. `ww check` reports these as `#NOT-ALLOWED!`, and the runtime refuses to load them as well.
- **Only connectors reach the internet:** `http` exists only in connector sheets, and only at the address the owner put in the panel. A full address written in a connector is refused.

## Checks

```
check "nothing is paid when the person says no"
    pretend Payments is empty
    pretend bank works
    pretend the person says no

    pay(25)

    expect COUNT(Payments where sent = Yes) = 0
```

Each check starts fresh: empty stand-ins and nothing remembered. A failed `expect` says what it got: `Expected COUNT(...) = 1, but it was 2, not 1.`

**Pretend phrases.** Anything else is an error that shows these examples. The runtime never guesses what a phrase means.

| For | Write |
|---|---|
| A table | `pretend Photos has 2 unsent photos for survey 7` (a Yes/No field as a word, `un` in front for No; then `for`/`with` field and value pairs) · `has 1 photo with room "Hall" and survey 7` · `is empty` |
| A connector | `works` · `fails once` · `fails 3 times` · `always fails` · `fails twice with Offline` · `is offline` · `returns "ok"` |
| The person | `pretend the person approves` · `pretend the person says no` |

A failing connector raises the first problem its `@errors(...)` lists, unless the phrase names one. A pretend connector that works gives back a placeholder; reading a field from it says to add `returns ...`.

## Connectors and addresses

Hand-written connectors use `http.get/post/put/patch/delete(path, body=...)`. The address is a decision for the owner, so it goes in the panel:

```
address office_server "https://office.example.com"
```

Without one, the program stops and asks the owner for it. Records sent as a body go as JSON fields. Errors map to problems: no answer is `Offline`, too slow is `Timeout`, 4xx is `Rejected`, 5xx is `Offline`.

## Not built yet

- **Screens:** pages show records, numbers, messages and buttons. There are no text boxes yet, so a screen can't take typed input, and a button can't belong to one row of a list. There's no app-store app: phones use `ww serve` in their browser.
- **Secrets:** connectors can't use API keys yet.
- **Syncing:** each field's sync rule is applied by `Table.merge`, but nothing syncs with a server yet.
- **Many devices:** `one at a time` and `only once` hold across runs on one device, not across devices.
- **Python-syntax checks:** the Python-syntax examples' checks use made-up stand-in options (`photo_store.fake(unsent=2)`), so they don't run. Connector stand-ins take `fail_next=` and `returns=`.
- **Clock:** `TODAY()` and `NOW()` aren't offered yet, because a formula that reads the clock isn't pure and the checker doesn't track that yet.
