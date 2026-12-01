# SPDX-License-Identifier: Apache-2.0
"""Tests for the WireWell prototype checker: each rule fires on what it should, and stays quiet on what it shouldn't."""

from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path

import pytest

from wirewell import check, context
from wirewell.__main__ import main
from wirewell.project import ProjectError

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"

PANEL = '''"""Test panel."""
LAYERS = {"shared": [], "domain": ["shared"], "data": ["domain", "shared"],
          "app": ["data", "domain", "shared"], "ui": ["app", "domain", "shared"]}
'''


def make(tmp_path: Path, files: dict[str, str], panel: str = PANEL) -> Path:
    (tmp_path / "panel.ww").write_text(panel)
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body).lstrip())
    return tmp_path


def codes(root: Path) -> list[str]:
    return [f.code for f in check.run(root).findings]


NET_ADAPTER = '''
    """Talk to the office."""


    @uses(Net)
    def fetch(x: int) -> int:
        return http.get(x)
'''


# --- the two example projects ------------------------------------------------

def test_good_example_is_clean():
    assert check.run(EXAMPLES / "good").findings == []


def test_bad_example_trips_every_rule_once():
    assert sorted(codes(EXAMPLES / "bad")) == sorted([
        "BROAD_EXCEPT", "CYCLE", "DUPLICATE", "EFFECT_UNDECLARED", "FORBIDDEN_EFFECT",
        "HELPER_UNTESTED", "LAYER_IMPORT", "MISSING_STATE", "MODULE_PURPOSE", "NOT_IDEMPOTENT",
        "NO_DEADLINE", "PAGE_SIDE_EFFECT", "PURE_LAYER_EFFECT", "RAW_WORDING", "TEST_TOUCHES_REAL",
        "UNAPPROVED_EFFECT", "UNKNOWN_LAYER",
    ])


# --- structure ---------------------------------------------------------------

def test_three_module_cycle_is_reported_once_with_the_whole_loop(tmp_path):
    root = make(tmp_path, {
        "app/a.ww": '"""A."""\nfrom app import b\n',
        "app/b.ww": '"""B."""\nfrom app import c\n',
        "app/c.ww": '"""C."""\nfrom app import a\n',
    })
    cycles = [f for f in check.run(root).findings if f.code == "CYCLE"]
    assert len(cycles) == 1
    assert "app/a.ww → app/b.ww → app/c.ww → app/a.ww" in cycles[0].message


def test_importing_down_the_layers_is_allowed(tmp_path):
    root = make(tmp_path, {"shared/s.ww": '"""S."""\n', "app/a.ww": '"""A."""\nfrom shared import s\n'})
    assert codes(root) == []


# --- deadlines and effects ---------------------------------------------------

def test_adapter_call_inside_deadline_passes_even_when_nested(tmp_path):
    root = make(tmp_path, {
        "data/api.ww": NET_ADAPTER,
        "app/use.ww": '''
            """Use it."""
            from data import api


            @uses(Net)
            def go() -> int:
                with deadline(seconds=5):
                    if True:
                        return api.fetch(1)
        ''',
    })
    assert codes(root) == []


def test_calling_an_app_function_that_uses_net_needs_no_deadline_of_its_own(tmp_path):
    root = make(tmp_path, {
        "data/api.ww": NET_ADAPTER,
        "app/use.ww": '''
            """Use it."""
            from data import api


            @uses(Net)
            def inner() -> int:
                with deadline(seconds=5):
                    return api.fetch(1)


            @uses(Net)
            def outer() -> int:
                return inner()
        ''',
    })
    assert codes(root) == []


def test_approve_before_sending_money_passes(tmp_path):
    root = make(tmp_path, {
        "data/bank.ww": '"""Bank."""\n\n\n@uses(MoveMoney)\ndef send(plan: Plan) -> Receipt:\n    return sftp.put(plan)\n',
        "app/pay.ww": '''
            """Pay."""
            from data import bank


            @uses(MoveMoney)
            @idempotent(key="batch.id")
            def pay(batch: Batch) -> Receipt:
                plan = preview(batch)
                approve(plan)
                return bank.send(plan)
        ''',
    })
    assert codes(root) == []


def test_approve_after_sending_money_does_not_count(tmp_path):
    root = make(tmp_path, {
        "data/bank.ww": '"""Bank."""\n\n\n@uses(MoveMoney)\ndef send(plan: Plan) -> Receipt:\n    return sftp.put(plan)\n',
        "app/pay.ww": '''
            """Pay."""
            from data import bank


            @uses(MoveMoney)
            @idempotent(key="batch.id")
            def pay(batch: Batch) -> Receipt:
                receipt = bank.send(batch)
                approve(batch)
                return receipt
        ''',
    })
    assert codes(root) == ["UNAPPROVED_EFFECT"]


def test_oneoff_scripts_may_declare_destroy(tmp_path):
    panel = PANEL.replace('"ui":', '"scripts": ["data", "domain", "shared"], "ui":')
    root = make(tmp_path, {
        "scripts/oneoff/purge.ww": '"""Purge test rows once, with approval."""\n\n\n@uses(Destroy)\ndef purge() -> None:\n    ...\n',
    }, panel=panel)
    assert codes(root) == []


# --- tests and helpers -------------------------------------------------------

def test_real_call_inside_fakes_is_sealed(tmp_path):
    root = make(tmp_path, {
        "data/api.ww": NET_ADAPTER,
        "data/api_test.ww": '''
            """Tests."""
            from data.api import fetch


            def test_fetch():
                with fakes(http=fake_http()):
                    assert fetch(1) == 1
        ''',
    })
    assert codes(root) == []


def test_helper_referenced_from_a_test_counts_as_tested(tmp_path):
    root = make(tmp_path, {
        "shared/fmt.ww": '"""Fmt."""\n\n\ndef money(c: int) -> str:\n    return str(c)\n\n\ndef _private(c: int) -> str:\n    return str(c)\n',
        "shared/fmt_test.ww": '"""T."""\nfrom shared import fmt\n\n\ndef test_money():\n    assert fmt.money(1) == "1"\n',
    })
    assert codes(root) == []


# --- pages -------------------------------------------------------------------

SEND_ADAPTER = '"""Mail."""\n\n\n@uses(SendExternal)\ndef send(m: Mail) -> None:\n    smtp.send(m)\n'
SUBMIT = '''
    """Submit."""
    from data import mail


    @uses(SendExternal)
    @idempotent(key="survey_id")
    def submit(survey_id: int) -> Sent:
        plan = preview(survey_id)
        approve(plan)
        return mail.send(plan)
'''
PAGE = '''
    """Submitted screen."""
    from app import submit as sub


    @page(template=Detail)
    def submitted(survey_id: int) -> View:
        match load({loader}, survey_id):
            case Loading():
                return kit.skeleton(rows=1)
            case Empty():
                return kit.empty_state(words.NONE)
            case Failed(problem):
                return kit.error_state(words.FAILED, retry=reload)
            case Ready(s):
                return kit.status_card(words.DONE)
'''


def test_a_page_that_sends_email_while_it_loads_is_caught(tmp_path):
    root = make(tmp_path, {"data/mail.ww": SEND_ADAPTER, "app/submit.ww": SUBMIT,
                           "ui/submitted.ww": PAGE.format(loader="sub.submit")})
    assert codes(root) == ["PAGE_SIDE_EFFECT"]


def test_a_page_that_only_reads_is_fine(tmp_path):
    root = make(tmp_path, {"data/mail.ww": SEND_ADAPTER, "app/submit.ww": SUBMIT + '''

    def status(survey_id: int) -> Sent | None:
        return None
''', "ui/submitted.ww": PAGE.format(loader="sub.status")})
    assert codes(root) == []


def test_an_action_inside_a_button_handler_is_not_run_on_render(tmp_path):
    page = PAGE.format(loader="sub.status").replace(
        "        match load(",
        "        def send_now() -> None:\n            sub.submit(survey_id)\n\n        match load(",
    ).replace("kit.status_card(words.DONE)", "kit.button(words.SEND, on_tap=send_now)")
    root = make(tmp_path, {"data/mail.ww": SEND_ADAPTER, "app/submit.ww": SUBMIT + '''

    def status(survey_id: int) -> Sent | None:
        return None
''', "ui/submitted.ww": page})
    assert codes(root) == []


def test_questions_for_the_human_are_not_user_wording(tmp_path):
    root = make(tmp_path, {"ui/p.ww": '''
        """P."""


        def f() -> str:
            return unknown("Where is the customer's email address kept?")
    '''})
    assert codes(root) == []


# --- human-owned files -------------------------------------------------------

def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   cwd=root, check=True, capture_output=True)


def committed_project(tmp_path: Path) -> Path:
    root = make(tmp_path, {"app/a.ww": '"""A."""\n'})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    git(root, "checkout", "-q", "-b", "feat/x")
    return root


def test_editing_the_panel_on_a_branch_needs_a_human(tmp_path):
    root = committed_project(tmp_path)
    (root / "panel.ww").write_text(PANEL.replace('"app": [', '"app": ["ui", '))
    git(root, "commit", "-qam", "loosen the layers")
    assert codes(root) == ["HUMAN_OWNED_CHANGED"]


def test_uncommitted_panel_edit_is_caught_too(tmp_path):
    root = committed_project(tmp_path)
    (root / "panel.ww").write_text(PANEL + "\n# tweak\n")
    assert codes(root) == ["HUMAN_OWNED_CHANGED"]


def test_ordinary_code_changes_need_no_human(tmp_path):
    root = committed_project(tmp_path)
    (root / "app/a.ww").write_text('"""A, changed."""\n')
    assert codes(root) == []


# --- duplicates --------------------------------------------------------------

BODY = '''
    """{doc}"""


    def {name}({arg}: list[int]) -> int:
        total = 0
        for item in {arg}:
            if item > 0:
                total = total + {fn}(item, 1)
        return total
'''


def test_renamed_copy_is_a_duplicate(tmp_path):
    root = make(tmp_path, {
        "app/a.ww": BODY.format(doc="A.", name="one", arg="xs", fn="max"),
        "app/b.ww": BODY.format(doc="B.", name="two", arg="values", fn="max"),
    })
    assert codes(root) == ["DUPLICATE"]


def test_same_shape_calling_different_functions_is_not_a_duplicate(tmp_path):
    root = make(tmp_path, {
        "app/a.ww": BODY.format(doc="A.", name="one", arg="xs", fn="max"),
        "app/b.ww": BODY.format(doc="B.", name="two", arg="xs", fn="min"),
    })
    assert codes(root) == []


# --- honesty about coverage, and the CLI ------------------------------------

def test_a_check_that_checks_nothing_fails(tmp_path):
    root = make(tmp_path, {})
    assert codes(root) == ["COVERED_NOTHING"]


def test_missing_panel_is_a_clear_error(tmp_path):
    with pytest.raises(ProjectError, match="panel.ww"):
        check.run(tmp_path)


def test_invalid_syntax_names_the_file_and_line(tmp_path):
    root = make(tmp_path, {"app/broken.ww": '"""Broken."""\ndef f(:\n'})
    with pytest.raises(ProjectError, match="app/broken.ww:2"):
        check.run(root)


def test_json_output_is_machine_readable(capsys):
    assert main(["check", str(EXAMPLES / "bad"), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {"code", "path", "line", "message", "fix"} <= set(data["findings"][0])
    assert data["summary"].startswith("checked 14 modules")


def test_context_lists_shared_helpers_with_signatures():
    text = context.render(EXAMPLES / "good")
    assert "shared.plural.count(n: int, noun: str) -> str" in text
    assert "app/send_photos.ww: Send a survey's photos to the office one at a time" in text
