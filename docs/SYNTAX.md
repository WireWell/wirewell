# WireWell v3: guardrails you can read

*Design draft, 1 Dec 2026. The full list of rules is in `RULEBOOK.md`. **Built so far:** the checker reads this syntax. `GRAMMAR.md` says exactly which parts work today.*

## The goal in one sentence

**Built to code.** Real, working software for people who don't code, without the technical debt.

In practice: someone who knows spreadsheets or desktop databases, but has never coded, can direct an AI to build an app and then read the result well enough to check the AI's work. Meanwhile the tool supplies the developer discipline they don't know they need (see `RULEBOOK.md`).

## Why: what experienced people know that a beginner doesn't

AI-built projects go well when the person directing the AI already knows developer discipline, because *they* are the guardrails. They correct the AI over and over. A beginner wouldn't know to say any of this, so WireWell says it for them:

| What an experienced person has to tell the AI | What a beginner gets automatically |
|---|---|
| "Shared helpers, never reinvent" | `#COPY!`: two formulas doing the same thing is an error |
| "Never test against live data" | Checks can only `pretend`, never touch a real system |
| "Ask me, don't guess" | The AI writes `ask the owner "..."` and nothing goes live until it's answered |
| "Confirm every database write first" | `ask a person to confirm` is required before money or outside messages |
| "This was supposed to be a one-time write" | Every draft states what it's for; one-off jobs can't become features |
| "Did you push it?" / "Which version is live?" | `ww status` reads what's live, so nobody has to remember |
| "Fix the root problem", no monkeypatching | Workarounds don't exist in the language |
| "Why aren't you bumping versions?" | Publishing sets the version automatically |
| Never commit to main | You can't edit the live copy at all, only drafts |

**What no tool can do:** decide whether the app does the right thing *for the business*. Whether 412.5 cubic feet is the correct total, or whether a card charge is coded the way the business codes it, still takes a person who knows the business. Spreadsheet people are good at exactly that: they spot when a number looks wrong. So the split is:
- **The tool:** developer discipline.
- **The person:** business logic, written in words they can read.

---

## 1. The big picture, in spreadsheet terms

| You know (spreadsheets / desktop databases) | In WireWell |
|---|---|
| A workbook | A **workbook**: the whole app |
| A sheet | A **sheet**: one `.ww` file, one job |
| A formula: calculates, never changes other cells | A **formula**: calculates, never changes anything |
| A macro: does things | An **action**: does things (saves, sends, pays), and must say what it touches |
| A desktop-database table with typed fields | A **table** with typed fields: Text, Number, Currency, Date, Yes/No |
| A desktop-database query (select, append, update) | A **query**: `Photos where sent = No` |
| A desktop-database form or a web page | A **page**: one screen of the app, with records and buttons |
| A named range / LAMBDA in Name Manager | A **shared formula**: written once, used everywhere |
| Data validation | **Checks**: `check "..."` and `expect` |
| A protected sheet | **The panel**: only the owner opens it |
| a spreadsheet's circular reference warning | `#CIRCULAR!`: sheets can't refer to each other in a loop |
| `#REF!`, `#VALUE!` | WireWell problems look the same: `#NO-TIME-LIMIT!`, `#COPY!`, `#NEEDS-CONFIRM!` |
| "You are about to update 12 rows. Are you sure?" | `ask a person to confirm`, showing exactly what will happen |
| Save a copy before you experiment | A **draft**: all work happens in drafts; the live app can't be edited directly |

## 2. What it looks like

### A formula (calculates only)

```
about "Totals for the Summary screen."

formula total_cube(survey: Survey) as cubic feet
    = SUM(survey.items.cube * survey.items.count)

formula weight_estimate(survey: Survey) as pounds
    = ROUND(total_cube(survey) * 7 pounds per cubic foot, 0)
```

The spreadsheet function names (`SUM`, `IF`, `ROUND`, `COUNTIF`, `XLOOKUP`, `TEXT`, `TODAY`) work as they do in a spreadsheet, uppercase like a spreadsheet. A formula **can't** save, send or change anything. If the AI tries, that's an error.

### A table (like a desktop database)

```
about "Photos taken during a survey, kept on the device until the office has them."

table Photos
    id: AutoNumber
    survey: Surveys                 -- links to the Surveys table
    room: Text
    taken: Date and Time
    sent: Yes/No = No
    note: Text, keep unless blank   -- syncing never overwrites a note with nothing
```

That last line is your notes bug, prevented by one readable phrase. When syncing, each field says what happens: `keep unless blank`, `keep unless missing`, `newest wins` or `replace, but never with nothing`.

### An action (does things)

```
about "Send a survey's photos to the office one at a time, keeping any that fail."

use Photos, office_server, words.sending

action send_photos(survey: Survey)
    touches: internet, device storage
    one at a time per survey

    for each photo in Photos where survey = survey and sent = No
        send_one(photo)


action send_one(photo: Photo)
    touches: internet, device storage
    only once per photo

    try for up to 60 seconds
        let receipt = office_server.upload(photo)
    if it fails with Timeout, Offline
        stop                          -- the photo stays on the device; nothing is lost

    update Photos set sent = Yes where id = photo.id
```

Reading it out loud almost works as English, and each guardrail is visible:
- `touches:` lists what it uses (internet, device storage).
- `one at a time per survey` means no overlapping sends.
- `only once per photo` means a retry can never double-send.
- `try for up to 60 seconds` means it can never spin forever.
- `if it fails with Timeout, Offline` names the specific problems. A vague "if anything fails, ignore it" isn't allowed.

### Money and messages always stop for a person

```
action pay_vendors(batch: PaymentBatch)
    touches: bank
    only once per batch

    let plan = bank.preview(batch)      -- exactly who gets paid, how much
    ask a person to confirm plan        -- like a desktop database's "You are about to update 12 rows"

    try for up to 2 minutes
        bank.send(plan)
    if it fails with BankRejected, Timeout
        tell the owner words.payment_failed
```

If the AI leaves out `ask a person to confirm`, it's an error. Messages from another AI never count as confirmation.

### A page (one screen of the app)

```
about "The Summary screen for one survey."

use Surveys, total_cube, words.summary

page Summary(survey: Survey)
    layout: Detail

    show Surveys.get(survey)
        while loading:   placeholder 6 rows
        if empty:        message words.no_items
        if it fails:     problem words.load_failed, with Retry
        when ready:
            number  words.cube,   total_cube(survey)
            number  words.weight, weight_estimate(survey)
            photos  survey.photos

    button words.submit does submit_survey(survey)
```

- All four states (loading, empty, fails, ready) are required, so there's never a blank screen.
- Showing a form never changes anything. Actions happen only from a `button ... does`.
- Sentences live in `words`, so every screen says things the same way.

### Words (every sentence a person reads)

```
about "Everything the Summary screen says."

words summary
    no_items    = "No items yet. Tap a room to start."
    load_failed = "The summary didn't load. Check your signal and try again."
    cube        = "Total cube"
    weight      = "Estimated weight"
    submit      = "Submit survey"
```

### A check (a test)

```
check "a photo that fails to send stays on the device"
    pretend Photos has 2 unsent photos for survey 7
    pretend office_server fails once

    send_photos(7)

    expect COUNT(Photos where survey = 7 and sent = No) = 1
```

`pretend` replaces real systems with stand-ins. A check that touches a real system is an error (`#LIVE-DATA!`), which prevents the classic "a test posted a real record" accident.

### When the AI doesn't know something

```
let email = ask the owner "Where is the customer's email address kept?"
```

This works in a draft, but nothing can go live until the owner answers. Guessing isn't an option.

---

## 3. The few rules of the language

- **Indentation shows what belongs to what**, like an outline. There are no curly braces or semicolons.
- **`let`** creates a value: `let total = 0`. **`=`** compares, as in a spreadsheet formula: `if status = "Submitted"`. `<>` means "not equal", as in a spreadsheet.
- **`&`** joins text, as in a spreadsheet: `"Hello " & customer.name`.
- **`Yes` / `No`** for true and false, as in a desktop database.
- **`missing`** means "no value at all" and **`blank`** means "empty text". They're different, and the language makes you handle both: `if note is missing` versus `if note is blank`.
- **Units are part of the number:** `18.5 inches`, `12 cubic feet`, `7 pounds per cubic foot`. Adding inches to pounds is an error.
- **`--`** starts a note to the reader.
- **`give back`** returns a value from a multi-step formula:
  ```
  formula label(n: Number, noun: Text) as Text
      if n = 1
          give back "1 " & noun
      give back n & " " & noun & "s"
  ```

---

## 4. When the AI breaks a rule, it looks like a spreadsheet

```
#CIRCULAR!   photos.ww → sync.ww → photos.ww
  These sheets refer to each other in a loop, like a circular reference in a spreadsheet.
  Fix: move what both need into a shared sheet that both can use.

#NO-TIME-LIMIT!   sending.ww, line 14
  This talks to the internet but never gives up. A bad connection would leave the
  screen spinning forever.
  Fix: put it inside `try for up to 30 seconds`.

#COPY!   submit.ww, line 4
  This formula does the same thing as `photos_left_message` in sync.ww.
  Fix: keep one shared formula and use it in both places.

#NEEDS-CONFIRM!   pay.ww, line 9
  This pays money without asking a person first.
  Fix: add `ask a person to confirm plan` before sending.

#BLANK-SCREEN!   summary.ww, line 6
  This page has no `if it fails:` part, so a failed load would show an empty screen.

#PROTECTED!   panel.ww
  This draft changes the panel. Only the owner opens the panel, never the AI.

#LIVE-COPY!
  You're trying to change the live app. Work happens in drafts.
  Fix: ww draft "what you're changing"
```

The AI gets the same problems as structured data, so it can fix them itself, usually before the person ever sees them.

---

## 5. Checking the AI's work: the review sheet

The biggest help for a beginner is a plain-English summary of every change, generated from the code, never written by the AI. `ww review` produces it:

```
REVIEW: draft "email the customer when a survey is submitted"

NEW
  • action submit_survey (submit.ww)
      touches: internet, device storage, customer email
      ⚠ sends email to customers: asks a person to confirm each one
      gives up after 30 seconds · only once per survey
  • formula cube_text (shared) "412.5 cu ft"         ✓ has 2 checks
  • page Submitted: shows loading / empty / failed / sent      ✓ all states
  • 4 new sentences in words.submitted (read them below)

CHANGED
  • nothing existing was changed

QUESTIONS FOR YOU
  ? "Which email service should customer emails go through?"   (submit.ww, line 22)

CHECKS
  ✓ 6 of 6 checks pass · nothing touched real systems

SENTENCES CUSTOMERS AND SURVEYORS WILL SEE
  "Your survey is in. We've emailed {customer} a copy."
  "We couldn't email the customer. Tap Send to try again."
  ...
```

A person who has never coded can answer the questions that matter from this alone: Is this what I asked for? Does it contact anyone it shouldn't? Do the sentences read right? Is anything waiting on me?

---

## 6. Drafts instead of version-control jargon

Beginners don't need to learn version control. WireWell uses plain words and does the version-control work underneath:

| You say | What happens |
|---|---|
| `ww draft "fix the notes bug"` | Makes a safe working copy (a branch). The live app is untouched. |
| `ww check` | Runs every guardrail |
| `ww review` | Writes the plain-English review sheet |
| `ww send` | Sends the draft for review (pushes the branch and opens a pull request) |
| `ww publish` | **Owner only.** Makes it live, bumps the version and records what changed |
| `ww status` | Shows what's actually live right now |

Nobody, person or AI, can change the live app without going through a draft. the code host's branch protection enforces that too.

## 6½. The panel: where the dangerous switches live

In a house, the electrical panel is where the breakers are. It's locked, only a qualified person opens it, and every circuit can be switched on or off there. WireWell's **panel** (`panel.ww`) works the same way. It's the one protected place where the owner decides what the app is allowed to do. The AI can read it but never change it (`#PROTECTED!`).

```
panel for "Survey App"

-- Layers: which sheets may use which (one-way only)
order: shared, rules, words, connectors, actions, pages

-- Breakers: dangerous capabilities, OFF unless switched on here
breaker  send customer email        ON   because "submit confirmation, approved Dec 2026"
breaker  move money                 OFF
breaker  paid APIs                  OFF  -- "I don't want to incur additional cost"
breaker  write to ERP.APInvoice_Approval   ON   because "no API for approvals"
breaker  delete records             OFF  -- one-off jobs only, each confirmed

-- Areas expected to keep growing: share helpers at two copies, not three
expect growth in: intake, reports

-- Who can open the panel and publish
owner: jordan@example.com      -- the business owner, not the AI
```

How it works:
- **Every dangerous capability starts switched off:** outside messages, money, paid APIs, direct database writes, deletes. Code that needs one fails with a plain message ("*This sends customer email, but that breaker is OFF in the panel*") until the owner flips it, with a reason.
- **Each breaker that's ON needs a reason.** The review sheet lists every live breaker, so it's always visible what the app is allowed to do.
- **Flipping a breaker is a reviewed change.** It shows up on the review sheet as "⚡ panel change: *write to ERP.APInvoice_Approval* switched ON", and only the owner can publish it.
- **This is the guardrail the overnight trial showed we need.** Left alone, an AI will "fix" a failing rule by loosening the rules. In WireWell it physically can't: the panel is the owner's.

---

## 7. Connecting to other systems: APIs first

Vibe coders love APIs, and they're right to: using someone else's service beats writing your own. WireWell makes APIs the **easiest thing in the language**, and makes direct database writes deliberately hard.

**Why APIs are safer than writing straight into a database:** an API is the other system's front door. Its own validation, permissions, workflow and notifications all still run. Writing straight into its database over ODBC goes in through the back door and skips all of that. Real projects show what happens:
- survey writes into the portal's tables skipped its status updates and notifications;
- ERP text columns didn't pad themselves;
- an unfiltered query pulled in 27 test-company rows.

### 7.1 Connecting to an API: one command

```
ww connect formservice
ww connect https://api.example.com/api-description.json
```

WireWell reads the API's published description (its published API description) and builds a ready-to-use connector. Nobody writes connector code by hand. Then:

```
about "Bring in new W-9 forms from the forms service each morning."

use api FormService, Vendors

action import_w9s()
    touches: FormService (read), Vendors

    for each form in FormService.submissions(form: "W-9", since: yesterday)
        if form.tax_id is missing
            tell the owner words.w9_missing_tax_id & form.vendor_name
            skip
        add to Vendors (name: form.vendor_name, tax_id: form.tax_id, w9_received: today)
```

What the connector gives you **automatically**, with nothing to remember:

| Guardrail | How the API connector handles it |
|---|---|
| **Keys never in code** | `ww connect` asks for the API key once and stores it in the secure vault. Code says `FormService`, never the key. |
| **Time limits** | Every call has a time limit (30 seconds unless the connector says otherwise), shown on the review sheet. This satisfies the no-time-limit rule without extra lines. |
| **Named failures** | Every API has the same standard problems: `Offline`, `Timeout`, `Rejected`, `NotAllowed`, `RateLimited`, `NotFound`. `if it fails with ...` reads the same for every API. |
| **Only once** | For writes, the connector sends the API's own idempotency key where it supports one, so a retry can't create two records or charge twice. |
| **Retries and rate limits** | Safe automatic retries for reads; it backs off politely when the API says "slow down". |
| **Paging** | `for each` walks through every page of results automatically. |
| **Checking the answer** | Responses are checked against the API's description. A missing or wrongly typed field is a clear problem, not corrupt data. |
| **Fake for checks** | Every connector comes with a stand-in: `pretend FormService returns 3 W-9 submissions`. Testing against the real service is impossible by design. |
| **Cost** | Paid APIs declare their cost, and the workbook `budget` stops surprise bills ("no paid APIs" is one setting). |

### 7.2 Every API action is labelled by risk

When the connector is built, each API action gets a risk label. The labels decide which guardrails apply, so the beginner never has to:

| Label | Typical examples | What WireWell requires |
|---|---|---|
| **read** | List forms, look up an invoice, get a survey | Nothing extra |
| **write** | Create a record, update a status | `only once per ...` |
| **message** | Send an email (an email service), a text (a texting service), a chat post | `only once per ...` + `ask a person to confirm` |
| **money** | Charge a card (a payments service), send a payment, post to the accounting system | `only once per ...` + `ask a person to confirm` |
| **delete** | Delete anything | Blocked in the app. One-off jobs only, with confirmation. |

- **How labels are set:** standard web conventions set the starting label (GET reads, POST/PUT/PATCH writes, DELETE deletes). Well-known APIs come pre-labelled ("a payments service: create charge = money"). Anything unclear starts as **write** and is shown to the owner to confirm, so an AI can never quietly relabel a payment as a "read".

### 7.3 Databases over ODBC: allowed, with the danger zone fenced off

Some systems (older ERPs, desktop databases) only offer ODBC. WireWell supports it in three tiers:

**Reading: easy, with guardrails**
```
use database ERP, read only
    always filter Company_Code = "MAIN"

query open_invoices = ERP.APInvoice where status = "Open"
```
- The schema is read from the real database, so a misspelled column is caught before it runs.
- The `always filter` line is added to **every** query automatically, which prevents the test-company problem.
- Time limits apply, and SQL is never assembled from pieces of text.

**Writing: off by default. The owner switches a breaker on per table, with a reason:**
```
-- the panel (owner only)
allow writes to ERP.APInvoice_Approval
    because "the ERP has no API for approvals; confirmed with the controller"
```

**Every ODBC write then works like a desktop database's "You are about to update N rows":**
```
action approve_card_batch(batch: CardBatch)
    touches: ERP (write)
    only once per batch

    let change = ERP.preview update APInvoice_Approval
                     set approved = Yes
                     where batch_id = batch.id
    ask a person to confirm change          -- shows the exact rows and values
    ERP.apply change                   -- refuses if more rows would change than were previewed
```

The connector also:
- pads and trims text columns to their real widths;
- runs the write as one all-or-nothing transaction, so it rolls back on any failure;
- keeps an audit record (who, when, which rows, before and after).

**Never over ODBC:** `DELETE`, `DROP` and `TRUNCATE`, or writes to tables the owner hasn't allowed. Those are blocked outright.

**And every time an ODBC write is written,** WireWell asks: *"Does this system have an API? Writes through an API keep the system's own rules and notifications."* The direct write stays possible, but it's never the default and never invisible.

### 7.4 Hand-written connectors (rare)

For a system with no API description and no ODBC (a bank's SFTP, an old SOAP service), a developer writes a connector in plain Python, and the owner reviews it. It has to expose the same things as a generated one: typed actions, risk labels, standard failures and a stand-in for checks. Ready-made connectors for common systems (accounting systems, ERPs, cloud file storage, bank file formats) could be shared or sold, which is another possible business.

---

## 8. How it runs

WireWell compiles to ordinary Python. Its pages show as phone and web screens through the same runtime (`ww serve`), so the guardrails live in one place. That means:
- every Python library works through connectors, and API connectors are generated from the API's own description;
- the guardrail checker runs on the compiled result, so every rule carries over (this part is built: `ww check` compiles readable sheets first, and `ww python` shows the result);
- if WireWell ever went away, you'd keep readable Python.

---

## 9. Risks and how we'd test them

| Risk | How we find out |
|---|---|
| AIs write it less fluently than Python | Rerun the fluency trial (small, medium and large AI models, same feature, card only) on v3 syntax against the Python-syntax version |
| Beginners still can't read it | Show `send_one` and the review sheet to 3–5 spreadsheet/desktop-database people who don't code. Can they say what it does and spot a planted mistake? |
| Too limited for real apps | Port one real module (the survey app's photo sending, or a an earlier project intake) and see what's missing |
| Readable words hide a wrong business rule | The review sheet lists formulas and sentences for a person to check, and checks encode the business answers ("412.5 cu ft") the owner confirms |

---

## 10. Decisions for you

1. ~~`form` or `screen`?~~ Decided: **`page`**.
2. **`give back` or `return`?** "give back" is plainer English; "return" is what every coder and AI already uses. *Built as `give back` for now.*
3. **`=` for comparing, `let` for setting (spreadsheet style)?** This reads naturally to spreadsheet people, but AIs default to `==`. The checker would correct it every time. *Built this way: `==` is an error that says to use a single `=`.*
4. **Which APIs to pre-label first?** Likely Forms, an office-suite API, an accounting system, a payments service, a texting service and an email service.
5. **First real test:** port an a survey app screen, or a an earlier project intake?
