# SPDX-License-Identifier: Apache-2.0
"""`ww init <folder>`: start a new project that already passes inspection and its checks."""

from __future__ import annotations

import re
from pathlib import Path

STARTER: dict[str, str] = {
    "panel.ww": '''\
panel for "{name}"

-- Layers: which sheets may use which. Each may use the ones before it, never after.
order: shared, rules, words, connectors, tables, actions, pages

-- Breakers: dangerous capabilities stay OFF until you switch them on here, with a reason.
breaker send customer email   OFF
breaker move money            OFF
breaker delete records        OFF

owner: you@example.com        -- the business owner, not the AI
''',
    "shared/plural.ww": '''\
about "Say a count with the right noun: 1 job, 2 jobs."

formula count(n: Number, noun: Text) as Text
    if n = 1
        give back "1 " & noun
    give back n & " " & noun & "s"
''',
    "shared/plural_test.ww": '''\
about "Checks for shared/plural."

use count

check "a count says job or jobs"
    expect count(1, "job") = "1 job"
    expect count(3, "job") = "3 jobs"
''',
    "rules/jobs.ww": '''\
about "What the Jobs screen says about how much is left."

use count

formula jobs_left(n: Number) as Text
    = count(n, "job") & " left"
''',
    "words/jobs.ww": '''\
about "Everything the Jobs screen says."

words jobs
    no_jobs     = "No jobs left. Nice work."
    load_failed = "The jobs didn't load. Try again."
''',
    "tables/jobs.ww": '''\
about "Jobs to do, kept on this device."

table Jobs
    id: AutoNumber
    customer: Text
    hours: Number
    done: Yes/No = No
''',
    "actions/finish_job.ww": '''\
about "Mark a job as done."

use Jobs

action finish_job(job: Number)
    touches: Jobs
    only once per job

    update Jobs set done = Yes where id = job
''',
    "actions/add_job.ww": '''about "Add a job for a customer."

use Jobs

action add_job(customer: Text, hours: Number)
    touches: Jobs
    only once per customer              -- one open job per customer: adding it twice does nothing

    add to Jobs (customer: customer, hours: hours)
''',
    "actions/finish_job_test.ww": '''\
about "Checks for actions/finish_job."

use finish_job, Jobs

check "finishing a job marks only that job done"
    pretend Jobs has 3 jobs

    finish_job(2)

    expect COUNT(Jobs where done = Yes) = 1
    expect COUNT(Jobs where done = No) = 2
''',
    "pages/jobs.ww": '''\
about "The Jobs screen: what's left to do."

use Jobs, words.jobs

page JobList()
    layout: Detail

    show Jobs where done = No
        while loading:   placeholder 4 rows
        if empty:        message words.no_jobs
        if it fails:     problem words.load_failed, with Retry
        when ready:
            list  ready
''',
}

NEXT_STEPS = """Started a WireWell project in {folder}

Try these from inside that folder:
  ww check                       inspect it: no problems found
  ww test                        run its checks
  ww run add_job "Smith kitchen" 3
  ww show JobList                see the screen with that job on it
  ww show JobList --state empty  ...or any of its four states
  ww serve                       open it as a phone and web screen

Before your AI writes anything, have it read the output of `ww context`.
"""


def create(folder: Path, name: str | None = None) -> str:
    """Write the starter project. Refuses to touch a folder that already has files in it."""
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(f"{folder} already has files in it. Pick an empty or new folder.")
    title = name or re.sub(r"[-_]+", " ", folder.resolve().name).strip().title() or "My App"
    for rel, text in STARTER.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace("{name}", title.replace('"', "'")), encoding="utf-8")
    return NEXT_STEPS.format(folder=folder)
