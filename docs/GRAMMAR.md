# Readable WireWell: what the compiler accepts today

`docs/SYNTAX.md` is the design. This page is the reference for the part that's **built**: what `ww check` understands in a readable sheet, and what each line turns into. Every readable sheet compiles to the Python-syntax form (the one `docs/PROTOTYPE-CARD.md` describes), and every rule checks that form. Problems point back at the line in your sheet.

To see what any sheet compiles to:

```
ww python actions/send_photos.ww
```

## Which syntax a file is written in

A `.ww` file is **readable** when its first line (after any `--` notes) starts with `about`, `use`, `record`, `formula`, `action`, `page`, `words`, `table`, `check` or `panel`. Otherwise it's Python syntax. One project can mix both: hand-written connectors stay in Python, as the design says (§7.4).

## The basics

| Write | Means | Compiles to |
|---|---|---|
| `-- a note` | A note to the reader, to the end of the line | (dropped) |
| `"text"` | Text. Two quotes in a row (`""`) mean one quote, as in a spreadsheet | `'text'` |
| Indentation | What belongs to what, like an outline. Tabs count as 4 spaces | blocks |
| `let total = 0` | Make a value. A value can't be changed afterwards (`total = total + 1` is an error that says so). Names can't be WireWell words (`missing`, `blank`, `where`, ...) or Python's (`class`, `return`, ...) | `total = 0` |
| `=` `<>` `<` `>` `<=` `>=` | Compare, as in a spreadsheet. `==` is an error that says so | `==` `!=` ... |
| `&` | Join text: `"Hello " & name` | `join_text("Hello ", name)` |
| `+ - * /` | Arithmetic | the same |
| `and` `or` `not` | Combine conditions | the same |
| `Yes` / `No` | True and false | `True` / `False` |
| `missing` / `blank` | No value at all / empty text. Different things | `None` / `''` |
| `x is missing`, `x is not blank` | Test for them | `x is None`, `x != ''` |
| `18.5 inches`, `7 pounds per cubic foot` | A number with its unit | `Quantity(18.5, 'inches')` |
| `f(a, b, name: c)` | Call a formula or action, with named values | `f(a, b, name=c)` |
| `Photos where sent = No and room = "Hall"` | The records that match. Each condition starts with a field. Anything it calls runs straight away, so its effects count. `and`/`or`/`not` become `&`/`|`/`~` so the runtime can test each record | `Photos.where((row_.sent == False) & ...)` |
| `ask the owner "Where is the email kept?"` | A question only a person can answer | `unknown("...")` |
| `["Plan", "Build"]` | A list of values. Inside the brackets it may run over several lines, and may end with a comma | the same |
| `("first part " & "second part")` | Any value inside `( )` or `[ ]` may continue on the next lines | the same |
| `LINES("first line", "    second line")` | Text over several lines, one value per line (keeps leading spaces) | `LINES(...)` |
| `SUM`, `IF`, `ROUND`, `COUNT`, ... | Spreadsheet functions, in capitals | calls by the same name |

## A sheet

```
about "One line saying what this sheet is for."     -- first line, once
use Photos, office_server, words.sending            -- what it uses from other sheets
```

- `about` becomes the purpose line `ww context` shows. Leaving it out is `#NO-ABOUT!`.
- `use` finds each name in the project:
  - a formula, action, table or page another sheet defines;
  - or a sheet by its file name (a connector);
  - or `words.<name>`, a set of words, which the sheet then calls `words`.
- A name defined in two sheets is an error, never a guess. `use api FormService` reads the same as `use FormService`.

## record: a value made of named parts

```
record Step
    icon: Text
    title: Text
    done: Yes/No = No
```

Each field has a type and, optionally, a starting value after `=`; fields with a starting value go last. Make one with `Step("plan", "Plan")` or `Step(icon: "plan", title: "Plan", done: Yes)`, and read a part with `step.title`. A record can't be changed once it's made. Other sheets `use Step` like anything else. A type can be a list: `steps: List of Step`.

## formula: calculates, never changes anything

```
formula weight(cube: Number) as pounds = ROUND(cube * 7 pounds per cubic foot, 0)

formula label(n: Number, noun: Text) as Text
    if n = 1
        give back "1 " & noun
    otherwise if n = 0
        give back "no " & noun & "s"
    otherwise
        give back n & " " & noun & "s"
```

The value can go after `=` on the same line, on the next line, or come from steps ending in `give back`. An input can have a starting value, used when it's left out: `formula label(n: Number, noun: Text = "photo")`. Inputs with a starting value go last. A formula declares no `touches:`, so calling anything that touches the outside world is reported.

## action: does things, and says what it touches

```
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

| Line | Means | Compiles to |
|---|---|---|
| `touches: a, b (read), c` | What it uses. The words: internet, device storage, files, database, bank, money, customer email, email, text messages, messages, clock. Or the name of a table or connector. `(read)` means it only reads | `@uses(...)` |
| `one at a time per survey` | No overlapping runs for the same survey | `@serial_per("survey")` |
| `only once per photo` | A retry can never do it twice | `@idempotent(key="photo")` |
| `try for up to 30 seconds` (or minutes, hours) | Gives up instead of waiting forever | `with deadline(seconds=30):` |
| `if it fails with Timeout, Offline` | Straight after a `try`: the problems it handles, by name. `anything` is allowed, so the checker can explain why it's a mistake (`#HIDES-ERRORS!`) | `except (Timeout, Offline,)` |
| `for each photo in Photos where sent = No` | Repeat for each record | `for photo in ...:` |
| `if` / `otherwise if` / `otherwise` | Choose | `if` / `elif` / `else` |
| `stop` / `skip` / `give back x` | Finish / next item / finish with a value | `return None` / `continue` / `return x` |
| `update Photos set sent = Yes where id = photo.id` | Change matching records. `where` is required | `Photos.update(where=(row_.id == photo.id), sent=True)` |
| `add to Vendors (name: n, tax_id: t)` | Add a record | `Vendors.add(name=n, tax_id=t)` |
| `ask a person to confirm plan` | A person approves this exact plan before money or messages go out | `approve(plan)` |
| `tell the owner words.payment_failed` | Let the owner know | `tell_owner(...)` |

## table: typed fields, like a desktop database

```
table Photos
    id: AutoNumber
    survey: Surveys
    sent: Yes/No = No
    note: Text, keep unless blank
```

Each field has a type, then optionally a sync rule after a comma, then optionally a default after `=`. A table becomes a class offering `get`, `where` (they read device storage) and `add`, `update` (they read and save). Put tables in an adapter layer (`tables/` or `connectors/`), because they're storage. Then saving from an action needs `only once per`, like any outside write.

## words: every sentence a person reads

```
words summary
    no_items    = "No items yet. Tap a room to start."
    load_failed = "The summary didn't load. Check your signal and try again."
```

A page that writes a sentence inline instead is `#WORDS!`.

## page: one screen, every state handled

```
page Summary(survey: Survey)
    layout: Detail
    show Surveys.get(survey)
        while loading:   placeholder 6 rows
        if empty:        message words.no_items
        if it fails:     problem words.load_failed, with Retry
        when ready:
            number  words.cube, total_cube(survey)
            photos  ready
    button words.submit does submit_survey(survey)
```

- **The four states:** `show` loads one thing. Each state line names a kit part and its values: `placeholder 6 rows` becomes `kit.placeholder(rows=6)`, and `with Retry` adds a retry. A missing state is `#BLANK-SCREEN!`.
- **The loaded value:** inside `when ready:`, the loaded value is called `ready`. `show` may also load a plain value (`show survey.totals`); anything it calls runs while the page shows, so it can't save, pay or send.
- **Parts inside parts:** parts indented under a part are handed to it as a list, after its other values. Named values (`sunken: Yes`) go last.

  ```
  when ready:
      section "how", words.how_title, sunken: Yes      -- kit.section('how', words.how_title, [
          steps ready.steps                             --     kit.steps(ready.steps),
          button_row                                    --     kit.button_row(),
                                                        -- ], sunken=True)
  ```
- **Buttons:** `button ... does ...` runs its action only when tapped, never while the page shows. Buttons show with the ready state, and with the empty one too, since an empty list is when "Add" matters most. A page whose `show` runs an action that saves, pays or sends is `#CHANGES-ON-SHOW!`.

## check: a test that can only pretend

```
check "a photo that fails to send stays on the device"
    pretend Photos has 2 unsent photos for survey 7
    pretend office_server fails once

    send_photos(7)

    expect COUNT(Photos where survey = 7 and sent = No) = 1
```

Each `pretend` gives a stand-in for one system (a table or a connector, by name), and the steps run against the stand-ins. `pretend the person approves` (or `says no`) answers `ask a person to confirm`. `docs/RUNTIME.md` lists the phrases `ww test` understands. Every system a step reaches needs its own `pretend`: a step that reaches one with no stand-in is `#LIVE-DATA!`, naming the missing one. Put checks in a sheet ending in `_test.ww`.

## The panel

```
panel for "Survey App"
order: shared, rules, words, connectors, tables, actions, pages
breaker send customer email ON because "submit confirmation, approved Dec 2026"
breaker move money OFF
expect growth in: intake, reports
owner: jordan@example.com
only people change: kit/*, design/*
base branch: main
address office_server "https://office.example.com"
```

| Line | Effect |
|---|---|
| `order:` | Each layer may use only the layers before it. The names also set each layer's role: `connectors`, `tables`, `data` are adapters; `shared`, `rules`, `domain` must be pure; `shared` holds helpers that need checks; `pages`, `ui` are pages; `kit` is the component kit |
| `breaker <name> ON because "..." / OFF` | The name says what it guards, read as whole words in this order: "write to" (writing to other systems), delete (deleting), money/pay/payment (moving money), email/message/text (outside messages). "Write to payroll" is a write, not money. While a breaker is OFF, any action that does that thing is `#BREAKER-OFF!`; if two breakers guard the same thing, one OFF keeps it off. Switching one ON needs a reason; ON for writes or deletes also lifts `#FORBIDDEN!` |
| `only people change:` | More files that only a person may change, besides the panel itself (`#PROTECTED!`) |
| `address <connector> "https://..."` | Where a connector's `http` calls go when the program runs |

## Problems, as they appear for readable sheets

Readable sheets get the same rules as Python ones, shown in readable words, with spreadsheet-style labels:

`#CIRCULAR!` `#NO-TIME-LIMIT!` `#COPY!` `#NEEDS-CONFIRM!` `#BLANK-SCREEN!` `#PROTECTED!` `#LIVE-DATA!` `#UNDECLARED!` `#TWICE!` `#HIDES-ERRORS!` `#NOT-PURE!` `#FORBIDDEN!` `#NO-ABOUT!` `#WRONG-FOLDER!` `#WRONG-WAY!` `#NO-CHECK!` `#CHANGES-ON-SHOW!` `#WORDS!` `#BREAKER-OFF!` `#UNKNOWN-EFFECT!` `#NOT-ALLOWED!`

The rule's code is shown too, e.g. `#NO-TIME-LIMIT!  actions/send.ww:6  (NO_DEADLINE)`, and `--json` gives both.

## Connectors

Connectors stay hand-written in Python syntax until `ww connect` exists (see `PROTOTYPE-CARD.md`). Each connector function says what it does with `@uses(...)`, using only these effects:

| Effect | For |
|---|---|
| `Net` | Calling a service over the internet |
| `SendExternal` | Email, texts and other messages to people outside. **An email connector must say this**, so that sending needs `ask a person to confirm` |
| `MoveMoney` | Payments and anything that moves money |
| `Db`, `Read` | Reading a database or service |
| `Write` | Saving to a system |
| `Disk` | Files and device storage |
| `Clock` | Reading the time |
| `WriteForeign`, `Destroy` | Writing to another team's system, deleting. Forbidden unless the owner switches the breaker on |

A made-up name (`@uses(CustomerEmail)`) is `#UNKNOWN-EFFECT!`. An action that says it touches money or customer email must still `ask a person to confirm`, even if its connector is labelled only `Net`.

A connector function can carry its own time limit with `@time_limit(seconds=30)`, as generated API connectors will. It must give a number of seconds. Calling it then needs no `try for up to`.

## Not built yet

- **Systems and tools:** `use database ... always filter`, ODBC previews (`ERP.preview update ...`), `ww connect`, the review sheet (`ww review`) and drafts (`ww draft`, `ww send`, `ww publish`).
- **Units:** the checker doesn't catch adding inches to pounds yet. The runtime refuses it when it runs.
- **Line numbers on continued lines:** a problem inside a value that spans several lines (inside brackets) is reported at the line where the value starts.
- **Ask, don't guess:** `ww run` refuses while an `ask the owner` question is open; publishing doesn't exist yet.
- **Running it:** see `docs/RUNTIME.md` for `ww test`, `ww run`, `ww show` and `ww serve`, and what isn't built yet.
