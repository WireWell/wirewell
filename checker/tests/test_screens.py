# SPDX-License-Identifier: Apache-2.0
"""Tests for phone and web screens (`ww serve`): pages draw as HTML, taps run actions, and the guardrails hold."""

from __future__ import annotations

import copy
import json
import http.client
import http.server
import re
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from wirewell.init import create
from wirewell.runtime import run_checks
from wirewell.runtime.pages import View, kit, reload
from wirewell.runtime.screens import Drawing, page_title, plan_html
from wirewell.runtime.serve import App, make_handler
from wirewell.runtime.tables import Record

CLOSE_WEEK = """\
about "Close a week: mark every open job done, after a person checks the list."

use Jobs

action close_week(week: Number)
    touches: Jobs
    only once per week

    let open = Jobs where done = No
    ask a person to confirm open
    update Jobs set done = Yes where done = No
"""

CLOSE_WEEK_TEST = """\
about "Checks for actions/close_week."

use close_week, Jobs

check "closing the week finishes every open job, once the person approves"
    pretend Jobs has 3 jobs
    pretend the person approves

    close_week(48)

    expect COUNT(Jobs where done = No) = 0
"""

JOBS_PAGE = """\
about "The Jobs screen: what's left to do this week."

use Jobs, close_week, add_job, words.jobs

page JobList(week: Number)
    layout: Detail

    show Jobs where done = No
        while loading:   placeholder 4 rows
        if empty:        message words.no_jobs
        if it fails:     problem words.load_failed, with Retry
        when ready:
            list  ready

    button words.close_week does close_week(week)
    button words.add_smith does add_job(words.smith, 3)
"""

JOBS_WORDS = """\
about "Everything the Jobs screen says."

words jobs
    no_jobs     = "No jobs left. Nice work."
    load_failed = "The jobs didn't load. Try again."
    close_week  = "Close the week"
    add_smith   = "Add the Smith kitchen job"
    smith       = "Smith kitchen"
"""


@pytest.fixture
def jobs(tmp_path) -> Path:
    root = tmp_path / "jobs"
    create(root, "Jobs")
    for rel, text in {"actions/close_week.ww": CLOSE_WEEK, "actions/close_week_test.ww": CLOSE_WEEK_TEST,
                      "pages/jobs.ww": JOBS_PAGE, "words/jobs.ww": JOBS_WORDS}.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def open_jobs(root: Path) -> list[str]:
    """The customers of jobs not done yet, read straight from the saved records."""
    saved = root / ".ww-data" / "tables" / "Jobs.json"
    rows = json.loads(saved.read_text(encoding="utf-8"))["rows"] if saved.exists() else []
    return [r["customer"] for r in rows if not r["done"]]


def add_job(root: Path, customer: str, hours: float) -> None:
    """A job saved before the screens open (the server keeps the project loaded, so not through run_action)."""
    saved = root / ".ww-data" / "tables" / "Jobs.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps({"next_id": 2, "rows": [{"id": 1, "customer": customer, "hours": hours, "done": False}]}),
                     encoding="utf-8")


# ---------------------------------------------------------------- approving records (found while building screens)

def test_a_record_can_be_shown_to_a_person_and_approved(jobs):
    record = Record("Jobs", {"id": 1, "customer": "Lee porch"})
    copied = copy.deepcopy(record)
    assert copied == record and copied is not record
    assert all(r.passed for r in run_checks(jobs)), [r.message for r in run_checks(jobs) if not r.passed]


# ---------------------------------------------------------------- drawing

def test_every_part_draws_and_nothing_in_a_value_becomes_part_of_the_page():
    view = kit.column(
        kit.list([Record("Jobs", {"id": 1, "customer": "<script>alert(1)</script>", "hours": 2.0, "done": False})]),
        kit.number("Hours left", 3.0),
        kit.problem("It didn't load.", retry=reload),
        kit.placeholder(rows=2),
        kit.mystery("Shown anyway", colour="blue"),
        kit.button("Go <now>", on_tap=lambda: None),
    )
    page = Drawing().draw(view)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "<dt>Customer</dt>" in page and "<dt>Id</dt>" not in page  # ids aren't for people
    assert ">2<" in page and ">No<" in page and ">3<" in page   # as a spreadsheet shows them
    assert "Try again" in page and page.count("ww-bar") == 2
    assert 'data-part="mystery"' in page and "Shown anyway" in page and "blue" in page
    assert "Go &lt;now&gt;" in page and "disabled" in page        # no tap form given: buttons can't be pressed


def test_buttons_are_numbered_like_ww_show_tap():
    drawing = Drawing(lambda n, label, shown: f"[{n}:{label}]")
    drawing.draw(kit.column(kit.button("A", on_tap=print), kit.row(kit.button("B", on_tap=print))))
    assert drawing.buttons == ["A", "B"]
    assert [b.args[0] for b in View("column", (kit.button("A"), kit.row(kit.button("B"))), {}).buttons()] == ["A", "B"]


def test_a_plan_shows_every_field_the_person_approves():
    shown = plan_html([Record("Jobs", {"id": 4, "customer": "Lee porch"})])
    assert "<dt>Id</dt>" in shown and "Lee porch" in shown and shown.startswith('<ol class="ww-plan">')
    assert page_title("JobList") == "Job list" and page_title("send_photos") == "Send photos"


# ---------------------------------------------------------------- the server

class Browser:
    """A person's browser: keeps the cookie, follows nothing on its own."""

    def __init__(self, port: int):
        self.port, self.cookie = port, ""

    def request(self, method: str, path: str, form: dict | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)  # Host still says localhost
        body = urllib.parse.urlencode(form, doseq=True) if form is not None else None
        sent = {"Host": f"localhost:{self.port}", **({"Cookie": self.cookie} if self.cookie else {}), **(headers or {})}
        if body is not None:
            sent["Content-Type"] = "application/x-www-form-urlencoded"
            sent.setdefault("Origin", f"http://localhost:{self.port}")
            sent.setdefault("Sec-Fetch-Site", "same-origin")
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        text = response.read().decode("utf-8")
        cookie = response.getheader("Set-Cookie")
        if cookie:
            self.cookie = cookie.split(";")[0]
        return response.status, response.getheader("Location"), text

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def post(self, path: str, form: dict, **kw):
        return self.request("POST", path, form, **kw)


@pytest.fixture
def served(jobs):
    app = App(jobs, wait=3)
    app.busy_wait = 0.2
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = Browser(server.server_address[1])
    status, location, _ = browser.get(f"/?key={app.key}")
    assert status == 303 and location == "/" and browser.cookie
    yield app, browser
    server.shutdown()
    server.server_close()
    app.close()


def tap_form(page_html: str, label: str) -> dict:
    """The fields of the form for the button with this label, as the browser would send them."""
    for form in re.findall(r'<form class="ww-tap".*?</form>', page_html, re.S):
        if f">{label}</button>" in form:
            return {k: [v] if k != "v" else re.findall(r'name="v" value="([^"]*)"', form)
                    for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', form)}
    raise AssertionError(f"no button {label!r}")


def finish(app: App, timeout: float = 5):
    end = time.time() + timeout
    while time.time() < end:
        job = app.active
        if job is not None and job.state in ("done", "asking"):
            return job
        time.sleep(0.02)
    raise AssertionError("the tap didn't finish")


def test_only_someone_with_the_printed_address_gets_in(served, jobs):
    app, browser = served
    stranger = Browser(browser.port)
    assert stranger.get("/")[0] == 403
    assert stranger.get("/?key=wrong")[0] == 403
    assert browser.get("/", headers={"Host": "evil.example:80"})[0] == 421  # a renamed address can't reach it
    status, _, page = browser.get("/")
    assert status == 200 and "Job list" in page


def test_a_page_shows_its_records_and_a_tap_runs_the_action(served, jobs):
    app, browser = served
    add_job(jobs, "Lee porch", 2)
    status, _, page = browser.get("/p/JobList?v=48")
    assert status == 200 and "Lee porch" in page
    status, location, _ = browser.post("/tap", tap_form(page, "Add the Smith kitchen job"))
    assert status == 303 and location.startswith("/job/")
    job = finish(app)
    assert job.ok and job.outcome == "Done."
    status, back, _ = browser.get(location)
    assert status == 303 and back.startswith("/p/JobList?v=48&done=")
    assert "Done." in browser.get(back)[2]
    assert len(open_jobs(jobs)) == 2


def test_taps_from_other_websites_or_without_the_form_token_are_ignored(served, jobs):
    app, browser = served
    page = browser.get("/p/JobList?v=48")[2]
    form = tap_form(page, "Add the Smith kitchen job")
    assert browser.post("/tap", form, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert browser.post("/tap", form, headers={"Origin": "http://evil.example"})[0] == 403
    assert browser.post("/tap", {**form, "token": ["guess"]})[0] == 403
    assert app.active is None and open_jobs(jobs) == []


def test_a_person_sees_the_exact_plan_and_only_their_yes_lets_it_go_ahead(served, jobs):
    app, browser = served
    add_job(jobs, "Lee porch", 2)
    page = browser.get("/p/JobList?v=48")[2]
    location = browser.post("/tap", tap_form(page, "Close the week"))[1]
    job = finish(app)
    assert job.state == "asking"
    status, _, asking = browser.get(location)
    assert status == 200 and "Before this goes ahead" in asking and "Lee porch" in asking
    assert "Busy" in browser.get("/p/JobList?v=48")[2]           # nothing else runs while the question is open
    fields = {k: [v] for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', asking.split('action="/answer"')[1])
              if k in ("token", "job", "question")}
    browser.post("/answer", {**fields, "question": ["an-older-question"], "yes": ["yes"]})
    assert job.state == "asking" and len(open_jobs(jobs)) == 1   # an answer to another question doesn't count
    browser.post("/answer", {**fields, "yes": ["yes"]})
    time.sleep(0.1)
    job = finish(app)
    assert job.state == "done" and job.ok, job.outcome
    assert open_jobs(jobs) == []


def test_a_no_or_no_answer_stops_the_action(served, jobs):
    app, browser = served
    add_job(jobs, "Lee porch", 2)
    page = browser.get("/p/JobList?v=48")[2]
    location = browser.post("/tap", tap_form(page, "Close the week"))[1]
    finish(app)
    asking = browser.get(location)[2]
    fields = {k: [v] for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', asking.split('action="/answer"')[1])
              if k in ("token", "job", "question")}
    browser.post("/answer", {**fields, "yes": ["no"]})
    time.sleep(0.1)
    job = finish(app)
    assert job.state == "done" and "You said no" in job.outcome
    assert len(open_jobs(jobs)) == 1

    browser.post("/tap", tap_form(page, "Close the week"))
    job = finish(app)
    assert job.state == "asking"
    time.sleep(3.3)                                               # nobody answers within the time allowed
    job = finish(app)
    assert job.state == "done" and "No one answered in time" in job.outcome
    assert len(open_jobs(jobs)) == 1


def test_a_tap_on_a_screen_that_changed_runs_nothing(served, jobs):
    app, browser = served
    page = browser.get("/p/JobList?v=48")[2]
    form = tap_form(page, "Add the Smith kitchen job")
    form["button"] = ["1"]                                        # button 1 is now something else
    browser.post("/tap", form)
    job = finish(app)
    assert not job.ok and "The screen changed" in job.outcome
    assert open_jobs(jobs) == []


def test_previews_show_every_state_on_phone_and_web_with_buttons_off(served, jobs):
    app, browser = served
    preview = browser.get("/preview/JobList?v=48")[2]
    assert preview.count("<iframe") == 8 and "Phone" in preview and "Web" in preview
    empty = browser.get("/p/JobList?v=48&state=empty")[2]
    assert "No jobs left" in empty and "disabled" in empty and 'action="/tap"' not in empty
    assert "didn" in browser.get("/p/JobList?v=48&state=failed")[2]
    assert "ww-placeholder" in browser.get("/p/JobList?v=48&state=loading")[2]


def test_a_sheet_that_stops_passing_inspection_stops_the_screens(served, jobs):
    app, browser = served
    assert "Job list" in browser.get("/p/JobList?v=48")[2]
    page = jobs / "pages" / "jobs.ww"
    page.write_text(page.read_text(encoding="utf-8").replace("        if empty:        message words.no_jobs\n", ""),
                    encoding="utf-8")
    shown = browser.get("/p/JobList?v=48")[2]
    assert "Not ready" in shown and "BLANK-SCREEN" in shown
