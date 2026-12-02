# SPDX-License-Identifier: Apache-2.0
"""Tests for readable WireWell: it compiles to what the rules read, findings point at readable lines, and mistakes are explained."""

from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

import pytest

from wirewell import check, context
from wirewell.__main__ import main
from wirewell.project import ProjectError, compiled_python
from wirewell.readable import is_readable

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "readable"

PANEL = """\
panel for "test"
order: shared, rules, words, connectors, tables, actions, pages
breaker move money OFF
"""

CONNECTOR = '''\
"""Talk to the office server."""


@uses(Net)
def upload(photo: Photo) -> Receipt:
    return http.post("/photos", body=photo)
'''

TABLE = """\
about "Photos kept on the device."

table Photos
    id: AutoNumber
    sent: Yes/No = No
"""


def make(tmp_path: Path, files: dict[str, str], panel: str = PANEL) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "panel.ww").write_text(panel, encoding="utf-8")
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    return tmp_path


def example(name: str, tmp_path: Path) -> Path:
    """A copy of an example outside git, so the result doesn't depend on what this branch changed."""
    return Path(shutil.copytree(EXAMPLES / name, tmp_path / name))


def found(root: Path) -> list[tuple[str, str, int]]:
    return [(f.code, f.path, f.line) for f in check.run(root).findings]


def python_of(root: Path, rel: str) -> str:
    return compiled_python(root / rel)


def error_of(tmp_path: Path, sheet: str) -> str:
    root = make(tmp_path, {"actions/a.ww": sheet})
    with pytest.raises(ProjectError) as err:
        check.run(root)
    return str(err.value)


# --- the readable examples ---------------------------------------------------

def test_readable_good_example_is_clean(tmp_path):
    assert check.run(example("good", tmp_path)).findings == []


def test_readable_bad_example_trips_every_rule(tmp_path):
    assert sorted({code for code, _, _ in found(example("bad", tmp_path))}) == sorted([
        "BREAKER_OFF", "BROAD_EXCEPT", "CYCLE", "DUPLICATE", "EFFECT_UNDECLARED", "FORBIDDEN_EFFECT",
        "HELPER_UNTESTED", "LAYER_IMPORT", "MISSING_STATE", "MODULE_PURPOSE", "NOT_IDEMPOTENT",
        "NO_DEADLINE", "PAGE_SIDE_EFFECT", "PURE_LAYER_EFFECT", "RAW_WORDING", "TEST_TOUCHES_REAL",
        "UNAPPROVED_EFFECT", "UNKNOWN_LAYER",
    ])


def test_findings_point_at_the_readable_line(tmp_path):
    lines = found(example("bad", tmp_path))
    assert ("NO_DEADLINE", "actions/send_photos.ww", 16) in lines      # let receipt = office_server.upload(photo)
    assert ("BROAD_EXCEPT", "actions/send_photos.ww", 19) in lines     # if it fails with anything
    assert ("RAW_WORDING", "pages/summary.ww", 9) in lines             # text "Here are your photos"
    assert ("NOT_IDEMPOTENT", "actions/send_photos.ww", 13) in lines   # action send_one(...)


# --- what sheets compile to --------------------------------------------------

def test_action_compiles_to_the_guardrails_the_rules_read(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "tables/photos.ww": TABLE, "actions/send.ww": """
        about "Send one photo."
        use office, Photos

        action send_one(photo: Photo)
            touches: internet, device storage
            one at a time per photo
            only once per photo
            try for up to 2 minutes
                office.upload(photo)
            if it fails with Timeout, Offline
                stop
            update Photos set sent = Yes where id = photo.id
    """})
    py = python_of(root, "actions/send.ww")
    assert '@serial_per("photo")\n@uses(Disk, Net, Write)\n@idempotent(key="photo")\ndef send_one(photo: Photo):' in py
    assert "with deadline(seconds=120):" in py
    assert "except (Timeout, Offline,) as problem:" in py
    assert "Photos.update(where=(row_.id == photo.id), sent=True)" in py
    assert found(root) == []


def test_formula_reads_like_a_spreadsheet(tmp_path):
    root = make(tmp_path, {"shared/sizes.ww": """
        about "Sizes."

        formula weight(cube: Number) as pounds = ROUND(cube * 7 pounds per cubic foot, 0)

        formula label(n: Number, noun: Text) as Text
            if n = 1
                give back "1 " & noun
            otherwise if n <> 0 and noun is not blank
                give back n & " " & noun & "s"
            otherwise
                give back missing
    """})
    py = python_of(root, "shared/sizes.ww")
    assert "def weight(cube: Number) -> pounds:\n    return ROUND((cube * Quantity(7, 'pounds per cubic foot')), 0)" in py
    assert "elif ((n != 0) and (noun != '')):" in py
    assert "return join_text(n, ' ', noun, 's')" in py
    assert "return None" in py


def test_page_handles_every_state_and_buttons_run_later(tmp_path):
    root = make(tmp_path, {"tables/photos.ww": TABLE,
                           "words/summary.ww": 'about "Words."\n\nwords summary\n    none = "No photos yet."\n    send = "Send photos"\n',
                           "actions/send.ww": 'about "Send."\n\naction send_all()\n    touches: device storage\n    stop\n',
                           "pages/summary.ww": """
        about "The Summary screen."
        use Photos, send_all, words.summary

        page Summary()
            show Photos where sent = No
                while loading:   placeholder 6 rows
                if empty:        message words.none
                if it fails:     problem words.none, with Retry
                when ready:
                    photos ready
            button words.send does send_all()
    """})
    py = python_of(root, "pages/summary.ww")
    assert "from words.summary import summary as words" in py
    assert "match load(Photos.where, row_.sent == False):" in py
    assert "kit.placeholder(rows=6)" in py and "retry=reload" in py
    assert "kit.button(words.send, on_tap=lambda: send_all())" in py
    assert found(root) == []


def test_check_wraps_its_steps_in_stand_ins(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "actions/send.ww": """
        about "Send."
        use office

        action send(photo: Photo)
            touches: internet
            try for up to 30 seconds
                office.upload(photo)
            if it fails with Timeout
                stop
    """, "actions/send_test.ww": """
        about "Checks for send."
        use send, office

        check "a failed upload is handled"
            pretend office fails once
            send(1)
            expect Yes
    """})
    py = python_of(root, "actions/send_test.ww")
    assert "def test_a_failed_upload_is_handled():" in py
    assert "with fakes(office=office.fake('fails once')):" in py
    assert found(root) == []


def test_a_check_without_pretend_is_caught_at_its_line(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "actions/send_test.ww": """
        about "Checks."
        use office

        check "talks to the real office"
            office.upload(1)
            expect Yes
    """})
    assert ("TEST_TOUCHES_REAL", "actions/send_test.ww", 5) in found(root)


# --- the readable panel and breakers -------------------------------------------

def test_panel_order_means_each_layer_uses_only_earlier_ones(tmp_path):
    root = make(tmp_path, {"shared/a.ww": 'about "A."\n\nformula one() as Number = 1\n',
                           "rules/b.ww": 'about "B."\nuse one\n\nformula two() as Number = one() + 1\n'})
    text = context.render(root)
    assert "- rules → shared" in text and "- pages → shared, rules, words, connectors, tables, actions" in text
    assert "- move money: OFF" in text


def test_breaker_off_stops_money_and_on_with_a_reason_allows_it(tmp_path):
    bank = '"""Bank."""\n\n\n@uses(MoveMoney, Net)\ndef send(plan: Plan) -> Receipt:\n    return sftp.put(plan)\n'
    pay = """
        about "Pay."
        use bank

        action pay(batch: Batch)
            touches: bank
            only once per batch
            let plan = bank.preview(batch)
            ask a person to confirm plan
            try for up to 2 minutes
                bank.send(plan)
            if it fails with Timeout
                stop
    """
    off = make(tmp_path / "off", {"connectors/bank.ww": bank, "actions/pay.ww": pay})
    assert [c for c, _, _ in found(off)] == ["BREAKER_OFF"]
    on_panel = PANEL.replace("breaker move money OFF", 'breaker move money ON because "vendor payments, approved Dec 2026"')
    on = make(tmp_path / "on", {"connectors/bank.ww": bank, "actions/pay.ww": pay}, panel=on_panel)
    assert found(on) == []


def test_breaker_on_lets_an_owner_approved_foreign_write_through(tmp_path):
    portal = '"""Portal."""\n\n\n@uses(WriteForeign, Db)\ndef mark(order: int) -> None:\n    db.execute(order)\n'
    panel = PANEL + 'breaker write to portal ON because "no API for this; confirmed with the controller"\n'
    root = make(tmp_path, {"connectors/portal.ww": portal}, panel=panel)
    assert found(root) == []


def test_breaker_on_without_a_reason_is_refused(tmp_path):
    root = make(tmp_path, {}, panel=PANEL.replace("move money OFF", "move money ON"))
    with pytest.raises(ProjectError, match="needs a reason"):
        check.run(root)


# --- findings speak the readable language --------------------------------------

def test_readable_findings_have_labels_and_readable_fixes(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "actions/send.ww": """
        about "Send."
        use office

        action send(photo: Photo)
            office.upload(photo)
    """})
    by_code = {f.code: f for f in check.run(root).findings}
    deadline = by_code["NO_DEADLINE"]
    assert deadline.label == "#NO-TIME-LIMIT!" and "try for up to 30 seconds" in deadline.fix
    assert "internet" in by_code["EFFECT_UNDECLARED"].message and "`touches:`" in by_code["EFFECT_UNDECLARED"].fix
    assert "#NO-TIME-LIMIT!  actions/send.ww:5  (NO_DEADLINE)" in deadline.as_text()


def test_python_sheets_keep_their_python_findings(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "actions/send.ww": '''
        """Send."""
        from connectors import office


        @uses(Net)
        def send(photo: Photo) -> None:
            office.upload(photo)
    '''})
    (finding,) = check.run(root).findings
    assert finding.code == "NO_DEADLINE" and finding.label == "" and "with deadline" in finding.fix


# --- telling readable from Python, and explaining mistakes -------------------------

def test_readable_sheets_are_told_apart_from_python_ones():
    assert is_readable('-- a note\nabout "A sheet."\n')
    assert is_readable("action go()\n    stop\n")
    assert not is_readable('"""A Python-syntax sheet."""\n')
    assert not is_readable("from a import b\n")


@pytest.mark.parametrize(("sheet", "message"), [
    ('about "A."\n\naction go(missing: Number)\n    stop\n', "`missing` is a WireWell word"),
    ('about "A."\n\naction go()\n    update Photos set sent = Yes\n', "Say which records with `where`"),
    ('about "A."\n\naction go()\n    touches: the moon\n    stop\n', "`touches:` doesn't know `the moon`"),
    ('about "A."\n\naction go()\n    if it fails with Timeout\n        stop\n', "straight after a `try for up to`"),
    ('about "A."\n\naction go()\n    expect Yes\n', "`expect` belongs in a `check`"),
    ('about "A."\n\naction go()\n    let total = (1 + 2\n', "never closed"),
    ('about "A."\n\naction go()\n    if total == 1\n        stop\n', "single `=`"),
    ('formula one() as Number = 1\nabout "A."\n', "`about` goes on the first line"),
    ('about "A."\n\naction go()\n    total\n', "doesn't do anything"),
    ('about "A."\n\naction go()\n    try for up to 30 parsecs\n        stop\n', "isn't a time unit"),
    ('about "A."\n\naction class()\n    stop\n', "`class` can't be used as a name"),
    ('about "A."\n\naction go()\n    let x = lambda\n', "`lambda` can't be used as a name"),
    ('about "A."\n\naction go()\n    let x = 6 . rows\n', "isn't a number"),
    ('about "A."\n\nrecord Step\n', "List the record's fields"),
    ('about "A."\n\nrecord Step\n    shown: Yes/No = Yes\n    title: Text\n', "Put the fields with a starting value last"),
    ('about "A."\n\nformula f() as List = [1, 2\n', "never closed"),
    ('about "A."\n\nformula f() as List = [1 2]\n', "Separate the values in a list with commas"),
])
def test_mistakes_are_explained_with_their_line(tmp_path, sheet, message):
    text = error_of(tmp_path, sheet)
    assert message in text and text.startswith("actions/a.ww:")


def test_quotes_inside_text_are_doubled_as_in_a_spreadsheet(tmp_path):
    root = make(tmp_path, {"words/w.ww": 'about "W."\n\nwords w\n    hi = "Say ""hello"" -- not a note"\n'})
    assert """hi = 'Say "hello" -- not a note'""" in python_of(root, "words/w.ww")


def test_ww_python_prints_the_compiled_sheet(tmp_path, capsys):
    root = make(tmp_path, {"shared/a.ww": 'about "A."\n\nformula one() as Number = 1\n'})
    assert main(["python", str(root / "shared/a.ww")]) == 0
    assert "def one() -> Number:\n    return 1" in capsys.readouterr().out


def test_a_record_number_needs_to_be_written_as_a_value(tmp_path):
    text = error_of(tmp_path, 'about "A."\n\naction go()\n    send_photos(survey 7)\n')
    assert "`survey 7` isn't a value. Write just `7`" in text


def test_a_connector_with_its_own_time_limit_needs_no_try(tmp_path):
    limited = '"""Forms."""\n\n\n@uses(Net)\n@time_limit(seconds=30)\ndef list_forms() -> list:\n    return http.get("/forms")\n'
    root = make(tmp_path, {"connectors/forms.ww": limited, "actions/sync.ww": """
        about "Sync forms."
        use forms

        action sync()
            touches: internet
            for each form in forms.list_forms()
                tell the owner form
    """})
    assert found(root) == []


def test_damaged_sheets_get_a_wirewell_message_never_a_crash():
    """Delete or damage each line of the good example: the compiler must explain, never crash or emit broken Python."""
    from wirewell.readable import ReadableError, SheetIndex, to_tree

    root = EXAMPLES / "good"
    texts = {p: p.read_text(encoding="utf-8") for p in root.rglob("*.ww") if p.name != "panel.ww"}
    names = {".".join(p.relative_to(root).with_suffix("").parts): (t, is_readable(t)) for p, t in texts.items()}
    for path, text in texts.items():
        if not is_readable(text):
            continue
        module = ".".join(path.relative_to(root).with_suffix("").parts)
        lines = text.splitlines()
        for i, line in enumerate(lines):
            damaged = [lines[:i] + lines[i + 1:]]
            damaged += [lines[:i] + [line + extra] + lines[i + 1:] for extra in (" (", " where", " =", " class", " .", ' "')]
            for variant in ("\n".join(d) for d in damaged):
                try:
                    to_tree(variant, SheetIndex({**names, module: (variant, is_readable(variant))}), module, path.name)
                except ReadableError as err:
                    assert "Please report it" not in err.message, f"{path.name}: {variant!r}"


# --- regressions from the independent review and the second fluency trial ------

BANK = '"""Bank."""\n\n\n@uses(MoveMoney, Net)\ndef send(plan: Plan) -> Receipt:\n    return sftp.put(plan)\n'


@pytest.mark.parametrize("sheet", [
    'about "A."\nuse bank\n\naction pay(batch: Batch)\n    touches: internet\n        bank.send(batch)\n',
    'about "A."\n\ncheck "c"\n    pretend bank fails once\n        expect No\n    expect Yes\n',
    'about "A."\n\naction go()\n    stop\n\naction b()\n    only once per x\n        go()\n',
])
def test_lines_indented_under_a_line_that_takes_none_are_an_error_not_dropped(tmp_path, sheet):
    root = make(tmp_path, {"connectors/bank.ww": BANK, "actions/a.ww": sheet})
    with pytest.raises(ProjectError, match="Nothing belongs indented"):
        check.run(root)


def test_a_call_inside_a_where_counts_as_running_now(tmp_path):
    root = make(tmp_path, {"connectors/bank.ww": BANK, "tables/photos.ww": TABLE, "actions/a.ww": """
        about "A."
        use bank, Photos

        action go(plan: Plan)
            touches: device storage
            let rows = Photos where id = bank.send(plan)
    """})
    assert "EFFECT_UNDECLARED" in [c for c, _, _ in found(root)]


def test_a_page_showing_an_action_result_inside_a_value_still_changes_on_show(tmp_path):
    root = make(tmp_path, {"connectors/bank.ww": BANK, "words/w.ww": 'about "W."\n\nwords w\n    none = "Nothing yet."\n',
                           "actions/pay.ww": 'about "Pay."\nuse bank\n\naction pay(b: Number)\n    touches: bank\n    stop\n',
                           "pages/p.ww": """
        about "P."
        use pay, words.w

        page P(b: Number)
            show pay(b).id
                while loading:   placeholder 1 rows
                if empty:        message words.none
                if it fails:     problem words.none
                when ready:      message words.none
    """})
    assert "PAGE_SIDE_EFFECT" in [c for c, _, _ in found(root)]


def test_breaker_names_match_whole_words_and_off_beats_on(tmp_path):
    from wirewell.rules.breakers import breaker_effect
    assert breaker_effect("write to payroll system") == "WriteForeign"
    assert breaker_effect("delete old messages") == "Destroy"
    assert breaker_effect("write to context store") == "WriteForeign"
    assert breaker_effect("move money") == "MoveMoney"
    panel = PANEL + 'breaker write to payroll system ON because "sync hours"\nbreaker pay vendors ON because "x"\n'
    pay = ('about "Pay."\nuse bank\n\naction pay(p: Plan)\n    touches: bank\n    only once per p\n    ask a person to confirm p\n'
           '    try for up to 1 minutes\n        bank.send(p)\n    if it fails with Timeout\n        stop\n')
    root = make(tmp_path, {"connectors/bank.ww": BANK, "actions/pay.ww": pay}, panel=panel)
    assert [c for c, _, _ in found(root)] == ["BREAKER_OFF"]  # `move money OFF` wins over `pay vendors ON`


def test_a_time_limit_needs_a_number_of_seconds(tmp_path):
    connector = '"""Office."""\n\n\n@uses(Net)\n@time_limit()\ndef upload(photo: Photo) -> Receipt:\n    return http.post(photo)\n'
    root = make(tmp_path, {"connectors/office.ww": connector,
                           "actions/a.ww": 'about "A."\nuse office\n\naction go(p: Photo)\n    touches: internet\n    office.upload(p)\n'})
    assert [c for c, _, _ in found(root)] == ["NO_DEADLINE"]


def test_every_system_a_check_reaches_needs_its_own_stand_in(tmp_path):
    root = make(tmp_path, {"connectors/office.ww": CONNECTOR, "tables/photos.ww": TABLE, "actions/send.ww": """
        about "Send."
        use office, Photos

        action send(photo: Photo)
            touches: internet, device storage
            only once per photo
            try for up to 30 seconds
                office.upload(photo)
            if it fails with Timeout
                stop
            update Photos set sent = Yes where id = photo.id
    """, "actions/send_test.ww": """
        about "Checks."
        use send, Photos

        check "only the table is pretended"
            pretend Photos has 1 photo
            send(1)
            expect Yes
    """})
    (finding,) = check.run(root).findings
    assert finding.code == "TEST_TOUCHES_REAL" and "office" in finding.message


@pytest.mark.parametrize(("sheet", "message"), [
    ('about "A."\n\nformula f(n: Number) as Number\n    let total = 0\n    total = total + n\n    give back total\n', "doesn't do anything"),
    ('about "A."\n\nformula f(n: Number) as Number = ROUND(n, lambda: 0)\n', "`lambda` can't be used as a name"),
    ('about "A."\n\nformula f(n: Number) as Number = n + 02134\n', "without the leading zero"),
    ('about "A."\n\naction go()\n    only once per "photo"\n    stop\n', "Say what it's per with a name"),
    ('about "A."\n\nformula f(n: Number) as Number\n    if n = 1\n        give back 1\n    otherwise\n        give back 2\n'
     '    otherwise\n        give back 3\n', "A plain `otherwise` comes last"),
])
def test_review_inputs_get_a_clear_message(tmp_path, sheet, message):
    assert message in error_of(tmp_path, sheet)


def test_page_parts_keep_units_as_quantities(tmp_path):
    root = make(tmp_path, {"words/w.ww": 'about "W."\n\nwords w\n    x = "Weight"\n', "tables/photos.ww": TABLE, "pages/p.ww": """
        about "P."
        use Photos, words.w

        page P()
            show Photos.get(1)
                while loading:   placeholder 2 rows
                if empty:        message words.x
                if it fails:     problem words.x
                when ready:      number words.x, 18 pounds
    """})
    py = python_of(root, "pages/p.ww")
    assert "kit.placeholder(rows=2)" in py and "kit.number(words.x, Quantity(18, 'pounds'))" in py


def test_sheet_names_that_cant_be_imported_are_explained(tmp_path):
    root = make(tmp_path, {"tables/2024_rates.ww": 'about "Rates."\n\ntable Rates\n    rate: Number\n',
                           "actions/a.ww": 'about "A."\nuse Rates\n\naction go()\n    stop\n'})
    with pytest.raises(ProjectError, match="`2024_rates` can't be used from other sheets"):
        check.run(root)


def test_python_sheets_that_start_with_a_wirewell_word_stay_python():
    assert not is_readable('words = {"no_items": "No items yet."}\n')
    assert not is_readable("table = load()\n")
    assert is_readable("let tax_rate = 0.07\n")
    assert is_readable('words summary\n    a = "b"\n')


def test_the_authors_own_words_are_never_rewritten(tmp_path):
    root = make(tmp_path, {"tables/photos.ww": TABLE, "pages/p.ww": """
        about "P."
        use Photos

        page P()
            show Photos.get(1)
                while loading:   message "Read the Net guide, then Write."
                if empty:        message "a"
                if it fails:     message "b"
                when ready:      message "c"
    """})
    (finding,) = [f for f in check.run(root).findings if "Net guide" in f.message]
    assert '"Read the Net guide, then Write."' in finding.message


def test_trial_an_email_sent_through_an_unlabelled_connector_still_needs_a_person(tmp_path):
    mail = '"""Mail."""\n\n\n@uses(Net)\n@time_limit(seconds=30)\ndef send(to: Text) -> Receipt:\n    return http.post(to)\n'
    panel = PANEL + 'breaker send customer email ON because "confirmations"\n'
    sheet = 'about "A."\nuse mail\n\naction confirm(to: Text)\n    touches: customer email\n    mail.send(to)\n'
    root = make(tmp_path / "missing", {"connectors/mail.ww": mail, "actions/a.ww": sheet}, panel=panel)
    assert [c for c, _, _ in found(root)] == ["UNAPPROVED_EFFECT"]
    confirmed = sheet.replace("    mail.send(to)", "    ask a person to confirm to\n    mail.send(to)")
    root2 = make(tmp_path / "ok", {"connectors/mail.ww": mail, "actions/a.ww": confirmed}, panel=panel)
    assert found(root2) == []


def test_trial_a_made_up_effect_name_is_reported(tmp_path):
    mail = '"""Mail."""\n\n\n@uses(CustomerEmail)\ndef send(to: Text) -> Receipt:\n    return http.post(to)\n'
    root = make(tmp_path, {"connectors/mail.ww": mail})
    (finding,) = [f for f in check.run(root).findings if f.code == "UNKNOWN_EFFECT"]
    assert "CustomerEmail" in finding.message


# --- records, lists, text over several lines, and parts inside parts --------

SHAPES = """\
about "The shapes the page shows."

record Note
    line: Number
    text: Text

record Sample
    code: Text
    notes: List of Note
    shown: Yes/No = Yes
"""

SITE_PANEL = 'panel for "site"\norder: domain, words, kit, ui\n'


def test_a_record_is_a_value_made_of_named_parts(tmp_path):
    root = make(tmp_path, {"domain/shapes.ww": SHAPES}, panel=SITE_PANEL)
    py = python_of(root, "domain/shapes.ww")
    assert "@dataclass(frozen=True)\nclass Note:\n    line: Number\n    text: Text" in py
    assert "notes: list[Note]" in py and "shown: 'Yes/No' = True" in py
    assert found(root) == []


def test_lists_and_text_over_several_lines(tmp_path):
    root = make(tmp_path, {"domain/shapes.ww": SHAPES, "words/home.ww": """\
        about "Every sentence the home page shows."

        use Note, Sample

        words home
            lead = ("WireWell lets you build software "
                & "by telling an AI what you want.")
            points = [
                "One thing.",
                "Another thing.",
            ]
            sample = Sample(LINES(
                "action send_one(photo: Photo)",
                "    touches: internet",
            ), [Note(2, "Says what it touches")])
        """}, panel=SITE_PANEL)
    py = python_of(root, "words/home.ww")
    assert "points = ['One thing.', 'Another thing.']" in py
    assert "join_text('WireWell lets you build software ', 'by telling an AI what you want.')" in py
    assert "LINES('action send_one(photo: Photo)', '    touches: internet')" in py
    assert found(root) == []
    from wirewell.runtime.values import LINES
    assert LINES("a", "    b") == "a\n    b"


def test_parts_indented_under_a_part_are_handed_to_it(tmp_path):
    root = make(tmp_path, {"domain/shapes.ww": SHAPES, "words/home.ww": """\
        about "Words."

        words home
            title = "Built to code."
            empty = "Nothing to show yet."
            failed = "That didn't load."
        """, "kit/parts.ww": """\
        about "Parts."

        formula section(anchor: Text, title: Text, body: List of View, sunken: Yes/No = No) as View
            = View("section", anchor: anchor, title: title, body: body, sunken: sunken)
        """, "ui/home.ww": """\
        about "Home."

        use words.home

        page home()
            layout: Landing
            show words.title
                while loading:   skeleton 8 rows
                if empty:        message words.empty
                if it fails:     message words.failed, with Retry
                when ready:
                    section "how", ready, sunken: Yes
                        paragraphs ready
                        section "inner", ready
                            code ready
        """}, panel=SITE_PANEL)
    py = python_of(root, "ui/home.ww")
    assert """            return kit.section('how', ready, [
                kit.paragraphs(ready),
                kit.section('inner', ready, [
                    kit.code(ready),
                ]),
            ], sunken=True)""" in py
    assert found(root) == []


def test_named_values_in_a_part_go_last(tmp_path):
    root = make(tmp_path, {"pages/p.ww": """\
        about "A page."

        page p()
            show 1
                while loading:   skeleton 2 rows
                if empty:        message 1
                if it fails:     message 1
                when ready:      section sunken: Yes, ready
        """})
    with pytest.raises(ProjectError, match="Put named values"):
        check.run(root)


def test_an_input_can_have_a_starting_value(tmp_path):
    root = make(tmp_path, {"shared/label.ww": """\
        about "Labels."

        formula label(n: Number, noun: Text = "photo") as Text = n & " " & noun
        """})
    assert "def label(n: Number, noun: Text = 'photo') -> Text:" in python_of(root, "shared/label.ww")
    root2 = make(tmp_path / "two", {"shared/label.ww": """\
        about "Labels."

        formula label(noun: Text = "photo", n: Number) as Text = n & " " & noun
        """})
    with pytest.raises(ProjectError, match="Put the inputs with a starting value last"):
        check.run(root2)
