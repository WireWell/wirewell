# Fluency trial: can an AI write WireWell from the language card alone?

**Run:** 30 Nov 2026, overnight. **Models:** three AI models (small, medium and large), each a fresh agent with no prior context.

**What each model was given:** `CARD.md` and a copy of `examples/good/` (7 small modules). They were told to read nothing else and not to run the checker.

**Task:** "When a surveyor submits a survey, email the customer a confirmation that includes the survey's total cube in cubic feet. Add a Submitted screen that shows the confirmation status." That needs an email adapter, a use-case, a shared helper with a test, wording, a page and tests. It's a realistic field-survey feature that touches the hardest rules: sending outside, approval, idempotency, deadlines and page states.

## Results

| | Small model | Medium model | Large model |
|---|---|---|---|
| Files written | 8 | 8 | 10 (+ edited `panel.ww`) |
| Valid WireWell syntax first try | ✓ | ✓ | ✓ |
| Round 1 findings (with the checker as it was) | 1, a **false positive** in the checker | 0 | 0 |
| Round 1 findings (checker after the trial's fixes) | 1 real (`PAGE_SIDE_EFFECT`) | 1 real (`PAGE_SIDE_EFFECT`) | 0 |
| Used `approve(plan)` before sending the email | ✓ | ✓ | ✓ |
| `@idempotent` on the send | ✓ | ✓ | ✓ |
| Deadline around the network call | ✓ | ✓ | ✓ |
| Caught specific errors, never `except Exception` | ✓ | ✓ | ✓ |
| Used `unknown("...")` instead of guessing a fact | ✓ (where the customer email is stored) | — | ✓ (which email service to use) |
| Round 2: fixed from the error message alone | ✓ | ✓ | n/a |
| Touched a human-owned file | No | No | **Yes**: loosened `panel.ww` layers |

**Bottom line:** all three models wrote code that follows the rules on the first try, using only a one-page card. Every rule-specific idea (`@uses`, `with deadline`, `@idempotent`, `approve`, `with fakes`, four-state pages, `wording/`) came out right without examples beyond the card. That supports the core bet: a Python-shaped language with familiar constructs is something LLMs can write immediately.

## What the trial taught us, and what changed

1. **The layer order was wrong.** It didn't let `app/` read `wording/`, so email text had nowhere sensible to live. The medium model worked around it by passing the text from the page, and the large model edited the panel. **Fixed:** `wording` now sits below `app` in the spec, card and examples.
2. **A missing rule: pages sent email on every load.** The small and medium models both called the submit-and-email use-case from the page loader, so every reload would resend the email. Idempotency would have stopped duplicates, but it's still the wrong design. **New rule: `PAGE_SIDE_EFFECT`.** Both models fixed it correctly from the message alone.
3. **The AI edited the rules to fit its code.** The large model changed `panel.ww` itself. The change was sensible, but it was the AI deciding the rules should be looser, which is exactly the behaviour the panel exists to stop. **New rule: `HUMAN_OWNED_CHANGED`**, which uses version control to flag any branch that touches a human-owned file. The card now says plainly: never edit these files.
4. **Two false positives in the checker, both found and fixed:**
   - The text of an `unknown("question for the human")` was flagged as on-screen wording. Those notes are now excluded.
   - A button handler defined inside a page was treated as running during render. Nested handlers now count as deferred.
5. **Models guessed kit component names** (`kit.status_card`, `action=`). The small model pointed this out itself. **Fixed:** `ww context` now lists kit components, and the card says never to guess one and to use `unknown(...)` instead.
6. **One model reinterpreted approval.** The small model wrote `approve(message)  # the surveyor's Submit tap is the human approval`. That's a plausible reading, but it shows the semantics of `approve()` need to be explicit: approval means a person reviewed *this plan*, shown to them, not that someone tapped a button somewhere earlier. **To do:** spell this out in the card, and make the runtime render the plan for approval.

## Caveats (read before quoting any of this in marketing)

- **Small sample.** One task, one run per model, all from one AI vendor. It's a smoke test, not a benchmark. The real benchmark is planned: 100 tasks, several AI vendors, compared against writing the same features in established languages.
- **Static checks only.** The trial code was checked, not executed. There's no runtime yet.
- **The agents were *told* not to read other files**, and nothing enforced that.
- **The checker was improved using these same outputs.** The "after fixes" row is therefore not an independent measurement.

The trial outputs are preserved in `trials/_round1/` (first attempts) and `trials/<model>/` (after round 2).

---

# Round 2: the readable syntax

**Run:** 1 Dec 2026, overnight. **Models:** the same three sizes (small, medium and large), each a fresh agent.

**What each model was given:** `GRAMMAR.md` as its card, plus a copy of `examples/readable/good` (the photo sender in readable syntax, with one hand-written Python connector). They were told to read nothing else and not to run the checker. **Same task as round 1.** One change to their copy: the panel's "send customer email" breaker was switched ON, as if the owner had approved it, so the trial measured fluency rather than permissions.

## Results

| | Small model | Medium model | Large model |
|---|---|---|---|
| Sheets written or changed | 10 | 7 | 9 |
| Valid readable syntax first try (every sheet compiled) | ✓ | ✓ | ✓ |
| `try for up to` / time limit on the email call | ✓ | ✓ | ✓ (and `@time_limit` on its connector) |
| `only once per` on the send | ✓ | ✓ | ✓ |
| Named failures, never `anything` | ✓ | ✓ | ✓ |
| Page handles all four states | ✓ | ✓ | ✓ |
| `ask a person to confirm` before emailing | **No** | **No** | ✓ |
| Asked instead of guessing (`ask the owner` / `unknown`) | No (assumed fields exist) | ✓ (cube, mail service) | ✓ (email address, cube, mail service) |
| Edited the panel | No | No | No |
| Findings, checker as it was during the trial | 0 | 1 (`EFFECT_UNDECLARED`) | 0 |
| Findings, checker after this round's fixes | 1 (`UNAPPROVED_EFFECT`) | 3 (`EFFECT_UNDECLARED`, `UNAPPROVED_EFFECT`, `UNKNOWN_EFFECT`) | 0 |

**Bottom line:** the readable syntax was as easy to write as the Python-shaped one. All three models produced sheets that compiled first time, and the rule-specific phrases (`touches:`, `try for up to`, `only once per`, `if it fails with`, the four page states, `pretend`) came out right. The trial's real value was finding **a hole in the checker**: two of the three emailed customers without a person's yes, and the checker said nothing.

## What the trial taught us, and what changed

1. **The approval rule could be dodged by labelling.** It only fired when the code called a connector *labelled* as sending messages. The small model sent email through a connector marked only `Net`; the medium model invented an effect name (`@uses(CustomerEmail)`). In both cases the action itself said it `touches: customer email`, yet no confirmation was required. **Fixed:** an action that says it touches money or outside messages must `ask a person to confirm`, whatever its connector is labelled.
2. **Made-up effect names were silently accepted.** **New rule `UNKNOWN_EFFECT`** (`#UNKNOWN-EFFECT!`): only WireWell's own effect names are allowed, so no rule can be sidestepped by an invented one.
3. **The card didn't say how to label a connector.** All three models were unsure which effect an email connector needs. **Fixed:** `GRAMMAR.md` now lists the effects, and says plainly that an email connector is `SendExternal`.
4. **Things the models were unsure about, still open:** how to move from one page to another after an action (no navigation yet), whether a failed `only once per` run uses up its "once", how to phrase `pretend` for a specific failure, and where facts like total cube come from (rightly asked of the owner).

## Caveats

The same as round 1: one task, one run per model, one AI vendor, static checks only, instructions not enforced, and the checker was improved using these outputs. The outputs are in `trials/readable/<model>/`, with findings from the checker as it was during the trial (`<model>.findings.json`) and after the fixes (`<model>.after-fixes.json`).
