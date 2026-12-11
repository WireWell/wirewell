# WireWell

**Built to code.** Real, working software for people who don't code, without the technical debt.

WireWell is a programming language for people who direct AI to write their code. It's designed so that someone who knows spreadsheets or desktop databases, but has never coded, can:
- read what the AI wrote, well enough to check it;
- rely on the tool to enforce the developer discipline they don't know they need.

That discipline includes:
- shared helpers instead of copy-paste;
- no circular references;
- tests that never touch live data;
- time limits on everything outside the app;
- a person approving every payment and customer message;
- drafts instead of editing the live app;
- a protected **panel** where the owner switches dangerous capabilities on and off.

> Status: **design, working checker, first runtime.** The checker reads the readable syntax (`docs/GRAMMAR.md` lists what works today) as well as the Python-syntax prototype, and enforces the same rules on both. The runtime (`docs/RUNTIME.md`) runs checks and actions, shows pages as phone and web screens (`ww serve`), and enforces the guardrails again while running. Screens can't take typed input yet.

## Get started

You need Python 3.12 or newer. Then:

```bash
pip install "git+https://github.com/WireWell/wirewell#subdirectory=checker"
ww init my-app
cd my-app
ww check                          # inspect it: no problems found
ww test                           # run its checks
ww run add_job "Smith kitchen" 3  # run an action
ww show JobList                   # see a screen, as text
ww serve                          # open the screens in a browser
ww report                         # one plain page for the owner: ready or not, and why
```

### Using an AI coding agent

The repo includes a skill that teaches an AI agent the WireWell loop: read the project map, write readable sheets, pass `ww check` and `ww test`, leave the owner's decisions alone, and finish with `ww report`. In Claude Code:

```
/plugin marketplace add WireWell/wirewell
/plugin install wirewell@wirewell
```

For other agents, give them [`claude-plugin/skills/wirewell/SKILL.md`](claude-plugin/skills/wirewell/SKILL.md) to read.

A WireWell sheet reads like this:

```
action send_one(photo: Photo)
    touches: internet, device storage
    only once per photo

    try for up to 60 seconds
        let receipt = office_server.upload(photo)
    if it fails with Timeout, Offline
        stop                          -- the photo stays on the device; nothing is lost

    update Photos set sent = Yes where id = photo.id
```

Leave out the time limit and `ww check` says `#NO-TIME-LIMIT!`, with the line and the fix. Send a customer email without `ask a person to confirm` and it says `#NEEDS-CONFIRM!`, and the runtime refuses to send it anyway.

## What's here

| Path | What it is |
|---|---|
| `docs/SYNTAX.md` | **The language design (v3).** Spreadsheet-familiar syntax, the panel and breakers, API-first connectors, the review sheet, drafts. Start here. |
| `docs/GRAMMAR.md` | The readable syntax as built: what each line means and what it compiles to |
| `docs/RUNTIME.md` | Running programs: `ww test`, `ww run`, `ww show`, `ww serve`, calling a project from Python, and the guardrails enforced while running |
| `docs/RULEBOOK.md` | The 53 developer-discipline rules, each marked with how it's enforced and whether the prototype does it yet |
| `docs/TRIALS.md` | Overnight fluency trial: can three AI models (small, medium and large) write WireWell from a one-page card? |
| `docs/PROTOTYPE-CARD.md` | The one-page card an AI reads to write the Python-syntax prototype |
| `checker/` | The checker (`ww check`, `ww context`, `ww python`, `ww report`) and the runtime (`ww test`, `ww run`, `ww show`, `ww serve`). Reads readable and Python-syntax sheets. Python 3.12+, standard library only. |
| `claude-plugin/` | The WireWell skill for AI coding agents (installable as a Claude Code plugin) |
| `examples/good/` | A small project that passes every rule |
| `examples/bad/` | The same project with one deliberate violation per rule |
| `examples/readable/` | The same two projects written in the readable syntax |
| `trials/` | What each AI model wrote in the fluency trial |

## Try the examples

```bash
cd checker
python3 -m wirewell check ../examples/readable/good   # the readable syntax: no problems found
python3 -m wirewell check ../examples/readable/bad    # each problem labelled, e.g. #NO-TIME-LIMIT!
python3 -m wirewell python ../examples/readable/good/actions/send_photos.ww   # what a sheet compiles to
python3 -m wirewell check ../examples/good      # the Python-syntax prototype: no problems found
python3 -m wirewell check ../examples/bad       # 17 problems, each with a plain-English fix
python3 -m wirewell check ../examples/bad --json
python3 -m wirewell context ../examples/good    # the project map an AI reads first
python3 -m pytest -q
```

## Run a program

```bash
cd checker
python3 -m wirewell test ../examples/readable/good                       # its checks, against stand-ins
python3 -m wirewell show Summary 7 --project ../examples/readable/good --state empty   # one screen, as text
```

`ww run`, `ww show` and `ww serve` refuse to start until the project passes `ww check`. See `docs/RUNTIME.md`.

## Links

- Website: [wirewell.org](https://wirewell.org)
- Code: [github.com/WireWell/wirewell](https://github.com/WireWell/wirewell)
- Contact: the form at [wirewell.org](https://wirewell.org/#updates) · Security reports: see [SECURITY.md](SECURITY.md)

## Licence

The code is licensed under the [Apache License 2.0](LICENSE). The name WireWell™ is a trademark of Windsor Holdings LLC (U.S. application Serial No. 50244384, pending) and isn't covered by the code licence; see [TRADEMARKS.md](TRADEMARKS.md).

Copyright 2026 Windsor Holdings LLC.
