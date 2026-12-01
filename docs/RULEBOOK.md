# The WireWell rulebook: basic developer discipline, built in

> **Built to code.** The goal: real, working software for people who don't code, without the technical debt.
> Someone who has never coded directs an AI, and what they get is software a senior developer would accept: it works, and it can still be changed safely a year from now.

These are the standard rules experienced developers follow, whatever language they use. A beginner directing an AI doesn't know them, and AIs break them constantly. WireWell enforces them, so the beginner gets the discipline without having to learn it.

**How a rule is enforced:**
- **Blocked:** the code won't run until it's fixed. The AI sees the problem in plain English and usually fixes it before the person ever sees it.
- **Automatic:** WireWell does it, and there's nothing to remember.
- **Flagged:** shown on the review sheet for a person to decide.

**Today:** ✓ means the prototype checker already enforces it (fully or partly). ○ means it's designed but not built yet.

---

## 1. Design and architecture

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Design before coding** | Plan it on paper first; changing a plan is cheap, changing tangled code is expensive | Every new feature starts with a **plan sheet** the AI writes and the person approves before any code exists. It's plain English: what it does, what data comes in and goes out, what it touches, and what could go wrong (offline, empty, entered twice, wrong input, no permission). The code is then checked against the plan: touching something the plan didn't list is blocked. | ○ |
| **Single responsibility** | Each piece has one job and one reason to change | Every sheet starts with `about "..."` (its one job). Oversized sheets, or sheets doing unrelated things, are flagged. | ✓ about · ○ size |
| **Separate business logic from infrastructure** | Business rules don't know about databases, screens or the internet | Formulas (business rules) can't touch anything outside. Only connectors talk to databases, APIs and services. Mixing them is blocked, so rules can be tested and outside systems swapped. | ✓ |
| **Composition over inheritance** | Build from small parts, not rigid family trees of classes | The language has no class inheritance at all. You combine small formulas, tables and actions. | ✓ by design |
| **Rule of Three** | Don't build a shared helper too early; the wrong abstraction is worse than a little duplication | **Rule of Three by default:** a similar pattern is *flagged* at two copies and must be shared at three. **Identical** copy-paste is blocked at two, because that's copying, not abstraction. **Growth areas:** when the owner knows an area will keep growing (like a client adding features fast), they mark it in the panel (`expect growth in intake, reports`), and there sharing is required at two. | ✓ identical · ○ similar, growth |
| **YAGNI** | Build only what's needed today | Each draft states its purpose, and code outside it is flagged. Unused formulas, sheets and table fields are blocked. | ○ |
| **One-way layers** | Higher pieces use lower pieces, never the reverse | The panel set the order, and upward references are blocked. | ✓ |
| **No circular references** | Nothing depends on itself in a loop | Blocked: `#CIRCULAR!`, showing the whole loop. | ✓ |

## 2. Code craft and readability

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Optimise for the reader** | Boring and obvious beats clever | The language is small, with one way to write each thing. Clever one-liners (deeply chained expressions, long single-line formulas) are flagged. | ○ |
| **Name things after their intent** | Names say what something is, not `x2` or `tmp` | Names must be real words, and single letters or vague names (`data`, `temp`, `thing2`) are blocked. There's one naming style. | ○ |
| **Short and shallow** | No pyramids of nested ifs; handle edge cases first | Nesting deeper than three levels is blocked. The language encourages guard lines at the top (`if note is missing` then `stop`), so the main path stays flat. Long formulas and actions are flagged. | ○ |
| **Minimise mutable state** | Prefer values that don't change; same input, same output | A `let` value can't be changed later. Formulas are pure (same input, same answer). Data changes only through actions updating tables. There are no shared variables. | ✓ pure formulas · ○ let |
| **Make invalid states impossible** | Bad data can't even be represented | Tables have strict field types, and choice lists work like a desktop database value lists: `status: one of Draft, Submitted, Synced`. Data is validated when it arrives. `missing` and `blank` are different. | ○ |
| **Delete dead code** | Don't comment out old code "just in case"; history remembers | Commented-out code is blocked (`#COMMENTED-CODE!`), and so is unused code. Every past version is kept automatically in drafts and history. | ○ |

## 3. Testing and verification

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Test behaviour, not internals** | Check what it does, not how | Checks can only call the public formulas and actions a sheet offers, never its private steps. `pretend` can stand in only for outside systems (connectors), never for the app's own pieces. | ○ |
| **Cover the unhappy paths** | Test empty, missing, offline, bad input and no permission, not just the sunny day | Every action that touches the outside must have checks for its failures (offline, timeout, rejected). The review sheet shows which unhappy paths are covered: offline ✓, empty ✗. | ○ |
| **Fast, repeatable, isolated tests** | A test gives the same answer every time, in any order | Checks can't use the real clock, random numbers or real systems; they say `pretend today is 1 Dec 2026`. Each check starts fresh, and checks run in a shuffled order to catch hidden dependencies. | ✓ no real systems · ○ rest |
| **Failing test before a bug fix** | Prove the bug exists, then prove it's fixed | A fix draft must add a check that fails on the old code and passes on the new. The tool verifies both. | ○ |
| **Test what you share** | Anything used in two places has a check | Blocked: a shared formula with no check. | ✓ |
| **Tests never touch real data** | Tests use stand-ins, never live systems | Blocked: `#LIVE-DATA!`. | ✓ |
| **Prove it's done** | "Done" means checked, not claimed | The review sheet is built from real results. A check run that checked nothing fails. | ✓ |

## 4. Version control and workflow

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Never change the live app directly** | Work on a copy, never the original | All work happens in drafts (branches), and editing live is blocked (`#LIVE-COPY!`). the code host branch protection enforces it too. | ○ |
| **Small, atomic saves** | Each save is one logical change that works on its own | Every `ww save` runs the checks, and a save that doesn't pass is refused. Large drafts are flagged with a suggestion to split them. | ○ |
| **Meaningful messages** | Say *why*, not just what | `ww save` asks why. The tool writes the "what" itself from the code, and a vague "why" ("fixes", "update") is refused. | ○ |
| **Integrate frequently** | Merge small changes often; old drafts rot | Drafts older than a few days are flagged. Drafts are kept up to date with the live app automatically, so conflicts stay small. | ○ |
| **Boy Scout rule** | Leave each file a bit cleaner than you found it | When a draft touches a sheet, the health report lists small cleanups in that sheet (a vague name, a magic number). They're optional, and the AI is nudged to fix one. | ○ |
| **Separate tidying from features** | Clean-up and new behaviour go in different changes | A draft is either `tidy` or a feature or fix. A `tidy` draft must leave every existing check passing *unchanged*, which proves behaviour didn't change. Large restructuring inside a feature draft is flagged. | ○ |
| **Review before it goes live** | A person looks before publishing | `ww send` opens a review, and only the owner can `ww publish`. | ○ |
| **The AI can't change the rules** | The AI can't loosen the rules to make its code pass | Blocked: `#PROTECTED!` when a draft changes the panel. | ✓ |
| **Version numbers** | Always know what's live | Publishing bumps the version automatically, and `ww status` reads what's live. | ○ |

## 5. Error handling and observability

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Fail fast and loudly** | Reject bad data at the door with a clear message | Data from outside is validated against table types and rules on arrival, so bad data stops there. | ○ |
| **Never swallow errors** | No "if anything fails, ignore it" | Blocked: problems must be named and handled (`if it fails with Timeout, Offline`). | ✓ |
| **No silent fallbacks** | Don't quietly substitute a default | A default must be marked as a fallback, and the user is told. | ○ |
| **Actionable errors and logs** | When something breaks, the log says what, where and with which record | Every action logs automatically: what ran, for which record (IDs) and the outcome. Secret and private fields are redacted automatically. A problem must carry context ("survey 12345, photo 12"). | ○ |
| **Timeouts on everything outside** | Never wait forever | Blocked: `#NO-TIME-LIMIT!`. | ✓ |
| **Idempotency** | Doing it twice by accident has no extra effect | Blocked: an outside write with no `only once per ...`. | ✓ |
| **Root cause, not workarounds** | Fix why it broke | Workaround tricks don't exist in the language, and a fix draft must state the cause. | ○ |
| **No blank screens** | A failure always shows something useful | Blocked: every form handles loading, empty, failed and ready. | ✓ |

## 6. Dependencies and maintenance

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **Every dependency is a liability** | Every outside library is something to patch and trust forever | Adding a library is an owner-only decision, made through a reviewed connector. The licence is checked, and versions are locked. A library pulled in for something small is flagged ("this is 10 lines; write it as a shared formula"). | ○ |
| **Automate formatting and checks** | Tools handle style; people handle meaning | One formatter with no options, the checker on every save, and the same checks on the code host before anything merges. | ✓ checker · ○ formatter, CI |
| **Document the why** | Code shows what happens; notes explain business rules and decisions | Every sheet has `about`. Named numbers need `source "..."`, and every exception, fallback and one-off job needs `because "..."`. | ✓ about · ○ rest |
| **Track deliberate shortcuts** | A hack gets a ticket and a deadline, or it becomes permanent | A bare `TODO` is blocked. A shortcut must be written `shortcut "..." ticket OPS-142 until 2027-01-31`. It appears on the health report, and the build fails when it expires. | ○ |

## 7. Safety: the rules beginners need most

These come straight from incidents in your own projects.

| Rule | In plain English | How WireWell enforces it | Today |
|---|---|---|---|
| **People approve money and outside messages** | Payments and customer emails are a human decision | Blocked: `#NEEDS-CONFIRM!`. Messages from an AI never count. | ✓ |
| **Showing never changes anything** | Opening a screen can't send, pay or save | Blocked: actions run only from buttons. | ✓ |
| **Least privilege** | Each piece touches only what it says it needs | Every action lists what it `touches:`, and anything else is blocked. | ✓ |
| **Don't write to systems you don't own** | Use the other system's front door | Blocked except through an approved connector. | ✓ |
| **Dangerous things start switched off** | Money, outside messages, deletes and writes to other systems are off until the owner says otherwise | Each is a **breaker** in the panel, OFF by default; code that needs one is `#BREAKER-OFF!` until the owner switches it ON with a reason. | ✓ |
| **Never delete without approval** | Deleting is permanent | The app can't delete. One-off cleanup jobs need a person's confirmation. | ✓ |
| **APIs first; direct database writes are the danger zone** | Go through the other system's front door, so its own checks, workflow and notifications still run | Connecting to an API is one command and fully guarded automatically. Reading a database over ODBC is allowed (read-only, filtered). Writing to one over ODBC is off by default, owner-enabled per table, and needs a previewed, confirmed, row-limited write. See SYNTAX.md §7. | ○ |
| **Ask, don't guess** | Unknown facts are questions for a person | `ask the owner "..."` blocks publishing until answered. | ✓ |
| **Secrets never in code** | Passwords and keys never go in the files | Blocked: anything that looks like a password, key or account number. | ○ |
| **Protect personal data** | Customer details are never logged or leaked | Private fields can't be logged, copied into text or saved unencrypted. | ○ |
| **Consistent look and wording** | Every screen looks and talks the same way | Shared layouts and components only, and every sentence lives in `words`. | ✓ words · ○ layouts |

---

## 8. Technical debt: why "it works" isn't enough

**Technical debt in plain English:** it's like a spreadsheet that works today, but is so full of copied formulas, hard-typed numbers and links nobody understands that no one dares change it. Every quick fix makes the next change slower and riskier. AI-written code piles up debt fast, because the AI makes each request *work* and never cleans up after itself.

WireWell's rule is that **debt can't build up silently.** Each source is blocked or flagged when it's created:

| Where debt comes from | What it looks like later | Which rule stops it |
|---|---|---|
| Copy-pasted logic | Fix a bug in one copy; the others stay broken | Rule of Three (§1) |
| Tangled references | Change one thing and three others break | Layers, circular references (§1) |
| No tests | Nobody dares change anything | Testing rules (§3) |
| Quick workarounds | "Don't touch that, it's held together with tape" | Root cause (§5), tracked shortcuts (§6) |
| Hard-typed numbers | Nobody knows where 7 came from | Document the why (§6) |
| Dead and commented-out code | Nobody knows what's safe to remove | Delete dead code (§2) |
| Inconsistent screens and wording | Every page looks and talks differently | Consistent look and wording (§7) |
| Giant files | One sheet that does everything | Single responsibility (§1) |
| Long-lived drafts | Painful merges, lost work | Integrate frequently (§4) |
| Unlocked libraries | Worked yesterday, broken today | Dependencies (§6) |
| "Temporary" exceptions | Rules switched off and forgotten | Every exception needs a reason, a ticket and an expiry date |

**The health report:** `ww health` is a "check workbook" button for the whole app. It counts:
- copied or similar logic;
- untested shared formulas;
- oversized sheets;
- unanswered questions;
- shortcuts and exceptions about to expire;
- unused code;
- stale drafts.

The target is always zero, and a beginner can see at a glance whether the app is getting messier or staying clean.

---

## Summary

- **53 rules in seven groups.**
- **26 are already enforced, fully or partly,** by the prototype checker, in both the readable syntax and the Python-syntax prototype.
- **27 are designed and still to build.**

Most of the remaining rules are well-understood checks:
- naming;
- nesting;
- dead code;
- secrets;
- draft workflow;
- formatter.

The genuinely new pieces are:
- the **plan sheet** (design before coding);
- **unhappy-path coverage**;
- the **review sheet**.

Those are the features that let a non-coder check the AI's work.

**For the beginner:** you don't need to know any of these rules exist. The AI runs into them, the checker explains each one in plain English, and the AI fixes its own work. You see:
- a **plan** to approve before anything is built;
- a **review sheet** afterwards, saying what changed, what it touches and what it needs from you.

