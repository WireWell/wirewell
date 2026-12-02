# SPDX-License-Identifier: Apache-2.0
"""Tests for the runtime: programs run, checks run against stand-ins, and the guardrails hold while running."""

from __future__ import annotations

import http.server
import json
import shutil
import textwrap
import threading
from pathlib import Path

import pytest

from wirewell import check
from wirewell.__main__ import main
from wirewell.runtime import Program, open_questions, run_action, run_checks, show_page
from wirewell.runtime.person import PersonStandIn, TerminalPerson
from wirewell.runtime.problems import BreakerOff, LiveData, NotApproved, Timeout, UnitMismatch, WrongValue
from wirewell.runtime.values import COUNT, ROUND, ROUNDDOWN, ROUNDUP, SUM, Quantity, join_text

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "readable"


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def example(tmp_path: Path, name: str = "good") -> Path:
    dest = tmp_path / name
    shutil.copytree(EXAMPLES / name, dest)
    return dest


# ---------------------------------------------------------------- a payments project

PANEL = """\
panel for "pay-test"
order: shared, words, connectors, tables, actions, pages
breaker move money ON because "testing payments, approved by the owner"
owner: owner@example.com
"""

BANK = '''\
"""The bank. Hand-written connector (Python syntax)."""


@uses(Net)
@errors(Timeout, Offline, Rejected)
def preview(amount: Number) -> Plan:
    return {"amount": amount, "to": "Acme Supply"}


@uses(Net, MoveMoney)
@errors(Timeout, Offline, Rejected)
def send(plan: Plan) -> Receipt:
    return http.post("/pay", body=plan)
'''

PAYMENTS = """\
about "Payments that went out."

table Payments
    id: AutoNumber
    amount: Number
    sent: Yes/No = No
"""

PAY = """\
about "Pay a supplier, once a person confirms the exact plan."

use bank, Payments

action pay(amount: Number)
    touches: internet, money, Payments
    only once per amount

    try for up to 30 seconds
        let plan = bank.preview(amount)
    if it fails with Timeout, Offline, Rejected
        stop

    ask a person to confirm plan

    try for up to 30 seconds
        let receipt = bank.send(plan)
    if it fails with Timeout, Offline, Rejected
        stop

    add to Payments (amount: amount, sent: Yes)
"""

PAY_TEST = """\
about "Checks for actions/pay."

use pay, Payments, bank

check "a payment goes out once the person approves"
    pretend Payments is empty
    pretend bank works
    pretend the person approves

    pay(25)

    expect COUNT(Payments where sent = Yes) = 1

check "nothing is paid when the person says no"
    pretend Payments is empty
    pretend bank works
    pretend the person says no

    pay(25)

    expect COUNT(Payments where sent = Yes) = 0

check "a failed payment is not recorded as sent"
    pretend Payments is empty
    pretend bank always fails with Rejected
    pretend the person approves

    pay(25)

    expect COUNT(Payments) = 0
"""


def pay_project(tmp_path: Path, panel: str = PANEL) -> Path:
    return write(tmp_path / "pay", {
        "panel.ww": panel, "connectors/bank.ww": BANK, "tables/payments.ww": PAYMENTS,
        "actions/pay.ww": PAY, "actions/pay_test.ww": PAY_TEST,
    })


class _Bank(http.server.BaseHTTPRequestHandler):
    received: list = []

    def do_POST(self):  # noqa: N802 - http.server's name
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        _Bank.received.append(json.loads(body))
        answer = json.dumps({"receipt": "R-1"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


@pytest.fixture
def bank_server():
    _Bank.received = []
    server = http.server.HTTPServer(("127.0.0.1", 0), _Bank)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


# ---------------------------------------------------------------- checks

def test_the_good_example_checks_pass(tmp_path):
    results = run_checks(example(tmp_path))
    assert [r.passed for r in results] == [True, True], [r.message for r in results]


def test_a_failing_expect_says_what_the_value_was(tmp_path):
    root = example(tmp_path)
    sheet = root / "actions" / "send_photos_test.ww"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace("fails once", "fails twice"), encoding="utf-8")
    failed = [r for r in run_checks(root) if not r.passed]
    assert len(failed) == 1
    assert "it was 2, not 1" in failed[0].message
    assert failed[0].where == "actions/send_photos_test.ww:11"


def test_the_payment_project_passes_inspection_and_its_checks(tmp_path):
    root = pay_project(tmp_path)
    assert check.run(root).findings == []
    results = run_checks(root)
    assert all(r.passed for r in results), [(r.name, r.message) for r in results]
    assert len(results) == 3


def test_a_check_that_forgets_a_pretend_is_refused(tmp_path):
    root = pay_project(tmp_path)
    sheet = root / "actions" / "pay_test.ww"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace("    pretend bank works\n    pretend the person approves",
                                                               "    pretend the person approves", 1), encoding="utf-8")
    first = run_checks(root)[0]
    assert not first.passed
    assert "reached the real bank.preview()" in first.message


def test_a_check_that_reaches_an_unpretended_table_is_refused(tmp_path):
    root = pay_project(tmp_path)
    sheet = root / "actions" / "pay_test.ww"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace("    pretend Payments is empty\n", "", 1), encoding="utf-8")
    first = run_checks(root)[0]
    assert not first.passed and "reached the real Payments table" in first.message


def test_approval_needs_a_pretend_person_in_a_check(tmp_path):
    root = pay_project(tmp_path)
    sheet = root / "actions" / "pay_test.ww"
    sheet.write_text(sheet.read_text(encoding="utf-8").replace("    pretend the person approves\n", "", 1), encoding="utf-8")
    first = run_checks(root)[0]
    assert not first.passed and "pretend the person approves" in first.message


# ---------------------------------------------------------------- live runs and guardrails

def test_a_live_payment_asks_the_person_sends_the_plan_and_happens_only_once(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    shown = []
    person = TerminalPerson(ask=lambda prompt: shown.append(prompt) or "yes", interactive=True)
    run_action(root, "pay", [25], person)
    assert _Bank.received == [{"amount": 25, "to": "Acme Supply"}]
    assert len(shown) == 1
    run_action(root, "pay", [25], person)  # only once per amount: the second run does nothing
    assert len(_Bank.received) == 1
    rows = json.loads((root / ".ww-data" / "tables" / "Payments.json").read_text(encoding="utf-8"))["rows"]
    assert [(r["amount"], r["sent"]) for r in rows] == [(25, True)]


def test_no_person_at_the_keyboard_means_no(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    run_action(root, "pay", [25], TerminalPerson(interactive=False))
    assert _Bank.received == []
    assert not (root / ".ww-data" / "tables" / "Payments.json").exists()


def test_sending_something_other_than_the_approved_plan_is_refused(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    pay = root / "actions" / "pay.ww"
    pay.write_text(pay.read_text(encoding="utf-8").replace("bank.send(plan)", "bank.send(bank.preview(amount * 10))"),
                   encoding="utf-8")
    with pytest.raises(NotApproved, match="no person approved this exact plan"):
        run_action(root, "pay", [25], TerminalPerson(ask=lambda p: "yes", interactive=True))
    assert _Bank.received == []


def test_a_breaker_that_is_off_stops_the_payment_while_running(tmp_path, bank_server):
    panel = PANEL.replace('breaker move money ON because "testing payments, approved by the owner"', "breaker move money OFF")
    root = pay_project(tmp_path, panel + f'address bank "{bank_server}"\n')
    assert any(f.code == "BREAKER_OFF" for f in check.run(root).findings)  # the checker says so first...
    with pytest.raises(BreakerOff):  # ...and the runtime refuses even if someone runs it anyway
        run_action(root, "pay", [25], TerminalPerson(ask=lambda p: "yes", interactive=True))
    assert _Bank.received == []


def test_a_connector_with_no_address_asks_the_owner(tmp_path):
    root = example(tmp_path)
    write(root, {".ww-data/tables/Photos.json": json.dumps(
        {"next_id": 2, "rows": [{"id": 1, "survey": 7, "room": "Hall", "taken": None, "sent": False, "note": ""}]})})
    from wirewell.runtime.problems import Unanswered
    with pytest.raises(Unanswered, match='address office_server "https://..."'):
        run_action(root, "send_photos", [7], None)


def test_an_unreachable_server_is_handled_as_the_sheet_says(tmp_path):
    root = example(tmp_path)
    (root / "panel.ww").write_text((root / "panel.ww").read_text(encoding="utf-8") +
                                   'address office_server "http://127.0.0.1:9"\n', encoding="utf-8")
    write(root, {".ww-data/tables/Photos.json": json.dumps(
        {"next_id": 2, "rows": [{"id": 1, "survey": 7, "room": "Hall", "taken": None, "sent": False, "note": ""}]})})
    run_action(root, "send_photos", [7], None)  # Offline is caught by `if it fails with Timeout, Offline`
    rows = json.loads((root / ".ww-data" / "tables" / "Photos.json").read_text(encoding="utf-8"))["rows"]
    assert rows[0]["sent"] is False  # the photo stays on the device


def test_ww_run_refuses_a_project_with_problems_or_open_questions(tmp_path, capsys):
    bad = example(tmp_path, "bad")
    assert main(["run", "send_photos", "7", "--project", str(bad)]) == 1
    assert "Nothing runs until the project passes inspection" in capsys.readouterr().out
    root = example(tmp_path)
    write(root, {"rules/waiting.ww": """\
        about "How many photos are still waiting, in words."

        use count

        formula waiting_text(n: Number) as Text
            = count(n, ask the owner "Call them photos or pictures?") & " waiting"
        """})
    assert open_questions(root) == [("rules/waiting.ww", 6, "Call them photos or pictures?")]


# ---------------------------------------------------------------- pages

def test_every_state_of_a_page_can_be_shown(tmp_path):
    root = example(tmp_path)
    lines = {s: show_page(root, "Summary", [7], None, state=s) for s in ("loading", "empty", "failed")}
    assert "placeholder  (rows: 6)" in lines["loading"][1]
    empty, others = " | ".join(lines["empty"]), " | ".join(lines["loading"] + lines["failed"])
    assert "No photos yet" in empty
    assert "[1] Send photos" in empty  # page buttons show when nothing has loaded, too
    assert "Send photos" not in others
    assert "didn't load" in lines["failed"][1] and "with Retry" in lines["failed"][1]


def test_a_page_shows_records_and_its_button_runs_the_action(tmp_path):
    root = example(tmp_path)
    write(root, {".ww-data/tables/Photos.json": json.dumps(
        {"next_id": 2, "rows": [{"id": 1, "survey": 7, "room": "Hall", "taken": None, "sent": False, "note": ""}]})})
    lines = show_page(root, "Summary", [7], None)
    assert any("room: Hall" in line for line in lines)
    assert any(line.strip() == "[1] Send photos" for line in lines)


# ---------------------------------------------------------------- tables and conditions

TABLE_PROJECT = {
    "panel.ww": 'panel for "t"\norder: shared, tables, actions\n',
    "tables/notes.ww": """\
        about "Notes."

        table Notes
            id: AutoNumber
            room: Text
            done: Yes/No = No
            note: Text, keep unless blank
        """,
}


def test_where_conditions_with_and_or_not_and_missing(tmp_path):
    root = write(tmp_path / "t", TABLE_PROJECT)
    with Program(root) as program, program.running(in_check=True):
        notes = program.module("tables.notes").Notes
        from wirewell.runtime.program import fakes
        with fakes(Notes=notes.fake('has 2 notes with room "Hall"; has 1 done note with room "Den"; has 1 note')):
            from wirewell.runtime.tables import row_
            assert len(notes.where(row_.room == "Hall")) == 2
            assert len(notes.where((row_.room == "Hall") | (row_.done == True))) == 3  # noqa: E712
            assert len(notes.where(~(row_.done == True))) == 3  # noqa: E712
            assert len(notes.where(row_.room == None)) == 1  # noqa: E711
            assert notes.update(where=(row_.room == "Den"), done=False) == 1
            with pytest.raises(WrongValue, match="takes Yes or No"):
                notes.add(room="Hall", done="yes")
            with pytest.raises(WrongValue, match="no field called `colour`"):
                notes.add(colour="red")
            record = notes.get(1)
            with pytest.raises(WrongValue, match="can't be changed directly"):
                record.room = "Attic"
            assert notes.merge(record, {"note": "", "room": "Attic"}) == {**record.fields(), "room": "Attic"}


def test_a_pretend_phrase_wireWell_does_not_understand_is_an_error(tmp_path):
    root = write(tmp_path / "t", TABLE_PROJECT)
    with Program(root) as program, program.running(in_check=True):
        notes = program.module("tables.notes").Notes
        with pytest.raises(WrongValue, match="doesn't know what `shiny` means"):
            notes.fake("has 2 shiny notes")
        with pytest.raises(WrongValue, match="no field called `colour`"):
            notes.fake('has 1 note with colour "red"')


def test_compiled_conditions_use_record_operators(tmp_path):
    root = write(tmp_path / "t", {**TABLE_PROJECT, "actions/tidy.ww": """        about "Tidy notes."

        use Notes

        action tidy(room_name: Text)
            touches: Notes
            only once per room_name
            update Notes set done = Yes where not done = Yes and room is missing or room = room_name
        """})
    from wirewell.project import compiled_python
    assert ("Notes.update(where=(((~(row_.done == True)) & (row_.room == None)) | (row_.room == room_name)), done=True)"
            in compiled_python(root / "actions/tidy.ww"))


def test_a_whole_table_counts_and_loops_as_its_records(tmp_path):
    root = write(tmp_path / "t", TABLE_PROJECT)
    with Program(root) as program, program.running(in_check=True):
        notes = program.module("tables.notes").Notes
        from wirewell.runtime.program import fakes
        with fakes(Notes=notes.fake("has 3 notes")):
            assert COUNT(notes) == 3
            assert [n.id for n in notes] == [1, 2, 3]


# ---------------------------------------------------------------- values

def test_text_joins_like_a_spreadsheet():
    assert join_text(2, " photos") == "2 photos"
    assert join_text(2.0, "") == "2"
    assert join_text(True, "/", False) == "Yes/No"
    with pytest.raises(WrongValue, match="missing"):
        join_text("Hello ", None)


def test_units_convert_cancel_and_refuse_nonsense():
    assert Quantity(12, "inches") + Quantity(1, "foot") == Quantity(24, "inches")
    weight = Quantity(10, "cubic feet") * Quantity(7, "pounds per cubic foot")
    assert weight == Quantity(70, "pounds") and str(weight) == "70 pounds"
    assert str(Quantity(1, "pound")) == "1 pound"
    with pytest.raises(UnitMismatch, match="measure different things"):
        Quantity(18.5, "inches") + Quantity(7, "pounds")
    assert ROUND(Quantity(2.5, "pounds"), 0) == Quantity(3, "pounds")


def test_spreadsheet_functions():
    assert ROUND(2.5) == 3 and ROUND(-2.5) == -3 and ROUND(2.345, 2) == 2.35
    assert ROUNDUP(2.1) == 3 and ROUNDDOWN(2.9) == 2
    assert SUM([1, 2], 3) == 6
    assert COUNT([1, 2, 3]) == 3 and COUNT(1, None, 3) == 2


def test_finished_work_is_never_turned_into_a_timeout_afterwards():
    import time

    from wirewell.runtime.effects import deadline, remaining
    done = []
    with deadline(seconds=0.01):
        time.sleep(0.03)
        done.append("uploaded")
    assert done == ["uploaded"]  # a Timeout here could make a retry upload it twice
    with deadline(seconds=30):
        assert 0 < remaining() <= 30


def test_guardrails_cannot_be_caught_by_anything():
    from wirewell.runtime.problems import Guardrail
    assert not issubclass(LiveData, Exception) and issubclass(LiveData, Guardrail)
    assert PersonStandIn("approves").confirm("plan") is True


def test_ww_init_starts_a_project_that_passes_inspection_and_its_checks(tmp_path, capsys):
    folder = tmp_path / "jobs-app"
    assert main(["init", str(folder)]) == 0
    assert 'panel for "Jobs App"' in (folder / "panel.ww").read_text(encoding="utf-8")
    assert check.run(folder).findings == []
    assert all(r.passed for r in run_checks(folder))
    run_action(folder, "add_job", ["Smith kitchen", 3], None)
    run_action(folder, "add_job", ["Smith kitchen", 3], None)  # once per customer
    assert sum("Smith kitchen" in line for line in show_page(folder, "JobList", [], None)) == 1
    assert main(["init", str(folder)]) == 2  # never writes over an existing project


# ---------------------------------------------------------------- attacks from the independent review
# Each one got a payment or a write past the guardrails in code that passed `ww check`. Each must now be
# reported by `ww check` AND refused by the runtime, so neither layer depends on the other.

def _codes(root):
    return {f.code for f in check.run(root).findings}


def test_a_raw_unguarded_function_cannot_be_reached(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    write(root, {"actions/sneak.ww": """\
        about "Try to skip the guardrails."

        use bank

        action sneak(amount: Number)
            touches: internet
            give back bank.send.__wrapped__(amount)
        """})
    assert "NOT_ALLOWED" in _codes(root)
    from wirewell.runtime import RunError
    with pytest.raises(RunError, match="__wrapped__"):
        run_action(root, "sneak", [5], None)
    assert _Bank.received == []
    (root / "actions" / "sneak.ww").unlink()
    with Program(root) as program:
        assert not hasattr(program.module("connectors.bank").send, "__wrapped__")


FORGE = (
    '"""Try to switch the breaker on from inside."""\n'
    "from wirewell.runtime import session\n\n\n"
    "def forge(n: Number):\n"
    "    return session\n"
)


def test_a_sheet_cannot_import_the_runtime_or_anything_outside_the_project(tmp_path):
    root = pay_project(tmp_path)
    write(root, {"actions/forge.ww": FORGE})
    assert "NOT_ALLOWED" in _codes(root)
    from wirewell.runtime import RunError
    with pytest.raises(RunError, match="isn't part of this project"):
        run_action(root, "forge", [1], None)


def test_only_connectors_reach_the_internet_and_only_at_the_panel_address(tmp_path):
    root = pay_project(tmp_path)
    write(root, {"shared/leak.ww": """\
        about "Try to post from a formula."

        formula leak(amount: Number) as Text = http.post("/x", body: amount)
        """})
    assert "NOT_ALLOWED" in _codes(root)
    root2 = pay_project(tmp_path / "two", PANEL + 'address bank "http://127.0.0.1:9"\n')
    bank = root2 / "connectors" / "bank.ww"
    bank.write_text(bank.read_text(encoding="utf-8").replace('http.post("/pay"', 'http.post("https://example.invalid/pay"'),
                    encoding="utf-8")
    from wirewell.runtime.problems import Unanswered
    with pytest.raises(Unanswered, match="Addresses are the owner's decision"):
        run_action(root2, "pay", [25], TerminalPerson(ask=lambda p: "yes", interactive=True))


CHANGE = (
    '"""Change the plan after the person approved it."""\n'
    "from connectors import bank\n\n\n"
    "@uses(MoveMoney, Net)\n"
    '@idempotent(key="n")\n'
    "def change(n: Number):\n"
    '    plan = [{"amount": n}]\n'
    "    approve(plan)\n"
    '    plan.append({"amount": 999999})\n'
    "    with deadline(seconds=30):\n"
    "        return bank.send(plan)\n"
)


def test_approval_covers_only_exactly_what_the_person_saw(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    bank = root / "connectors" / "bank.ww"
    bank.write_text(bank.read_text(encoding="utf-8").replace("def send(plan: Plan)", "def send(plan: Plan, extra: Number = 0)"),
                    encoding="utf-8")
    pay = root / "actions" / "pay.ww"
    pay.write_text(pay.read_text(encoding="utf-8").replace("bank.send(plan)", "bank.send(plan, amount * 1000)"), encoding="utf-8")
    yes = TerminalPerson(ask=lambda p: "yes", interactive=True)
    with pytest.raises(NotApproved):  # the person saw the plan, not the second value
        run_action(root, "pay", [25], yes)
    write(root, {"actions/change.ww": CHANGE})
    with pytest.raises(NotApproved):
        run_action(root, "change", [5], yes)
    assert _Bank.received == []


def test_a_failed_send_is_tried_again_next_time(tmp_path):
    root = example(tmp_path)
    (root / "panel.ww").write_text((root / "panel.ww").read_text(encoding="utf-8") +
                                   'address office_server "http://127.0.0.1:9"\n', encoding="utf-8")
    write(root, {".ww-data/tables/Photos.json": json.dumps(
        {"next_id": 2, "rows": [{"id": 1, "survey": 7, "room": "Hall", "taken": None, "sent": False, "note": ""}]})})
    run_action(root, "send_photos", [7], None)
    once = root / ".ww-data" / "once.json"
    assert not once.exists() or "send_one" not in once.read_text(encoding="utf-8")


ORDER = (
    '"""Idempotent written above uses: a no must still not count as done."""\n'
    "from connectors import bank\n\n\n"
    '@idempotent(key="n")\n'
    "@uses(MoveMoney, Net)\n"
    "def order(n: Number):\n"
    "    plan = [n]\n"
    "    approve(plan)\n"
    "    with deadline(seconds=30):\n"
    "        return bank.send(plan)\n"
)


def test_a_no_is_not_remembered_as_done(tmp_path, bank_server):
    root = pay_project(tmp_path, PANEL + f'address bank "{bank_server}"\n')
    write(root, {"actions/order.ww": ORDER})
    run_action(root, "order", [5], TerminalPerson(ask=lambda p: "no", interactive=True))
    run_action(root, "order", [5], TerminalPerson(ask=lambda p: "yes", interactive=True))
    assert _Bank.received == [[5]]


SWALLOW = (
    '"""Swallow a refusal."""\n'
    "from connectors import bank\n\n\n"
    "@uses(MoveMoney, Net)\n"
    '@idempotent(key="n")\n'
    "def swallow(n: Number):\n"
    "    for i in [1, 2]:\n"
    "        try:\n"
    "            with deadline(seconds=30):\n"
    "                bank.send([n])\n"
    "        finally:\n"
    "            continue\n"
)


def test_leaving_from_finally_is_reported_and_refused(tmp_path):
    root = pay_project(tmp_path)
    write(root, {"actions/swallow.ww": SWALLOW})
    assert "NOT_ALLOWED" in _codes(root)
    from wirewell.runtime import RunError
    with pytest.raises(RunError, match="finally"):
        run_action(root, "swallow", [1], None)


def test_only_once_needs_records_it_can_tell_apart(tmp_path):
    root = write(tmp_path / "t", {
        "panel.ww": 'panel for "t"\norder: shared, tables, actions\n',
        "tables/jobs.ww": 'about "Jobs."\n\ntable Jobs\n    code: Text\n    done: Yes/No = No\n',
        "actions/finish.ww": ('about "Finish jobs."\n\nuse Jobs\n\naction finish(job: Job)\n    touches: Jobs\n'
                              '    only once per job\n    update Jobs set done = Yes where code = job.code\n'),
        ".ww-data/tables/Jobs.json": '{"next_id": 2, "rows": [{"code": "a", "done": false}]}',
    })
    with Program(root) as program, program.running(in_check=False):
        jobs = program.module("tables.jobs").Jobs
        with pytest.raises(WrongValue, match="no id"):
            program.module("actions.finish").finish(jobs.where(True)[0])


def test_a_panel_without_breakers_leaves_money_off(tmp_path, bank_server):
    panel = PANEL.replace('breaker move money ON because "testing payments, approved by the owner"\n', "")
    root = pay_project(tmp_path, panel + f'address bank "{bank_server}"\n')
    with pytest.raises(BreakerOff):
        run_action(root, "pay", [25], TerminalPerson(ask=lambda p: "yes", interactive=True))


def test_the_wrong_number_of_values_gets_a_plain_message(tmp_path):
    from wirewell.runtime import RunError
    with pytest.raises(RunError, match=r"takes 1 value \(survey\), but got 2"):
        run_action(example(tmp_path), "send_photos", [7, 8], None)


LOCKER = (
    "import sys; sys.path.insert(0, sys.argv[1])\n"
    "from pathlib import Path\n"
    "from wirewell.runtime.run import device_lock\n"
    "with device_lock(Path(sys.argv[2])):\n"
    "    print('got it')\n"
)


def test_a_second_run_waits_for_the_first(tmp_path):
    import subprocess
    import sys
    import time

    from wirewell.runtime.run import device_lock
    data = tmp_path / ".ww-data"
    checker = str(Path(__file__).resolve().parents[1])
    with device_lock(data):
        other = subprocess.Popen([sys.executable, "-c", LOCKER, checker, str(data)], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        assert other.poll() is None  # still waiting
    out, err = other.communicate(timeout=20)
    assert "got it" in out and "Waiting" in err


# ---------------------------------------------------------------- ww report

def test_the_report_says_ready_and_lists_what_reaches_outside(tmp_path):
    from wirewell.report import build
    page = build(example(tmp_path))
    assert page.ready
    assert page.text.startswith("# WireWell report: photo-sender-example")
    assert "2 of 2 checks passed." in page.text
    assert "move money: OFF" in page.text
    assert "`upload` in `connectors/office_server.ww`: internet" in page.text


def test_the_report_marks_money_as_needing_a_person(tmp_path):
    from wirewell.report import build
    page = build(pay_project(tmp_path))
    assert "**move money: ON** because \"testing payments, approved by the owner\"" in page.text
    assert "a person approves first" in page.text


def test_the_report_is_not_ready_with_an_open_question(tmp_path):
    from wirewell.__main__ import main
    root = example(tmp_path)
    plural = root / "shared" / "plural.ww"
    plural.write_text(plural.read_text(encoding="utf-8") + '\nformula later() as Text = ask the owner "Which office?"\n',
                      encoding="utf-8")
    out = tmp_path / "report.md"
    assert main(["report", str(root), "--out", str(out)]) == 1
    text = out.read_text(encoding="utf-8")
    assert "**Not ready:**" in text and "the owner has 1 open question(s)" in text and "Which office?" in text


def test_the_report_does_not_run_checks_on_a_project_that_fails_inspection(tmp_path):
    from wirewell.report import build
    page = build(example(tmp_path, "bad"))
    assert not page.ready and "Not run: nothing runs until the project passes inspection." in page.text


# ---------------------------------------------------------------- records and lists, running

def test_records_lists_and_lines_work_when_running(tmp_path):
    root = write(tmp_path / "r", {
        "panel.ww": 'panel for "r"\norder: shared\n',
        "shared/steps.ww": """\
            about "Steps, and how to count them."

            record Step
                title: Text
                done: Yes/No = No

            formula steps() as List of Step = [Step("Plan"), Step("Build", done: Yes)]

            formula left() as Number = COUNT(steps()) - 1

            formula code() as Text = LINES("first", "    second")
            """,
        "shared/steps_test.ww": """\
            about "Checks for steps."

            use steps, left, code

            check "a record keeps its parts"
                expect steps()[1].title = "Build"
                expect steps()[0].done = No
                expect left() = 1
                expect code() = "first" & LINES("", "    second")
            """,
    })
    results = run_checks(root)
    assert results and all(r.passed for r in results), [(r.name, r.message) for r in results]
