# SPDX-License-Identifier: Apache-2.0
"""Tests for exact money, named rounding, text search and PARTS, and calling a project from Python."""

from __future__ import annotations

import json
import math
import random
import textwrap
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

import wirewell
from wirewell.runtime import run_checks
from wirewell.runtime.problems import NotApproved, WrongValue
from wirewell.runtime.tables import _check_value
from wirewell.runtime.values import (AVERAGE, CENTS, CONTAINS, ENDS_WITH, FIND, JOIN, MONEY, PARTS, ROUND, ROUNDDOWN,
                                     ROUNDING, ROUNDUP, SEARCH, SPLIT, STARTS_WITH, SUBSTITUTE, SUM, Money, as_text,
                                     join_text)


# ---------------------------------------------------------------- money is exact

def test_money_never_loses_a_cent_where_floats_do():
    assert 0.1 + 0.2 != 0.3
    assert MONEY("0.10") + MONEY("0.20") == MONEY("0.30")
    assert sum([MONEY("0.10")] * 10, 0) == MONEY(1)
    assert MONEY("1234.56") * 3 == MONEY("3703.68")
    third = MONEY("100") / 3                                  # dividing is the one step that can't be exact,
    assert third * 3 != MONEY(100)                            # so it's never quietly treated as if it were:
    assert ROUND(third, 2) * 3 == MONEY("99.99")              # the rounding is written down


def test_adding_up_random_amounts_matches_whole_cent_arithmetic():
    rng = random.Random(20261211)
    for _ in range(2000):
        cents = [rng.randint(-10**9, 10**9) for _ in range(rng.randint(1, 30))]
        assert SUM([CENTS(c) for c in cents]).cents == sum(cents)
        a, b = rng.choice(cents), rng.randint(-1000, 1000)
        assert (CENTS(a) * b).cents == a * b
        assert (CENTS(a) - CENTS(b)).cents == a - b


def _reference(numerator: int, denominator: int, how: str) -> int:
    """Rounds numerator/denominator cents to a whole cent with whole numbers only: the answer WireWell must match."""
    x = Fraction(numerator, denominator)
    floor, ceil = math.floor(x), math.ceil(x)
    if floor == ceil:
        return floor
    half = x - floor == Fraction(1, 2)
    if how == "toward positive":
        return ceil
    if how == "toward negative":
        return floor
    if how == "toward zero":
        return floor if x > 0 else ceil
    if how == "away from zero":
        return ceil if x > 0 else floor
    if not half:
        return floor if x - floor < Fraction(1, 2) else ceil
    return {"halves toward positive": ceil, "halves toward negative": floor,
            "halves away from zero": ceil if x > 0 else floor, "halves toward zero": floor if x > 0 else ceil,
            "halves to even": floor if floor % 2 == 0 else ceil}[how]


@pytest.mark.parametrize("how", list(ROUNDING))
def test_every_rounding_way_matches_a_whole_number_reference_to_the_cent(how):
    """A fee in basis points: amount x rate / 10000, rounded to the cent. Checked against pure integer math."""
    rng = random.Random(hash(how) & 0xFFFF)
    cases = [(c, bp) for c in (-150, -50, -1, 1, 50, 150, 123456) for bp in (5000, 2500, 275, 1)]
    cases += [(rng.randint(-10**8, 10**8), rng.randint(1, 10000)) for _ in range(3000)]
    for cents, bp in cases:
        fee = ROUND(CENTS(cents) * bp / 10000, 2, how)
        assert isinstance(fee, Money)
        assert fee.cents == _reference(cents * bp, 10000, how), (cents, bp, how)


def test_rounding_is_named_by_what_happens_to_a_half():
    def r(value, how):
        return ROUND(MONEY(value), 0, how)
    assert (r("2.50", "halves away from zero"), r("-2.50", "halves away from zero")) == (MONEY(3), MONEY(-3))
    assert (r("2.50", "halves toward positive"), r("-2.50", "halves toward positive")) == (MONEY(3), MONEY(-2))
    assert (r("2.50", "halves to even"), r("3.50", "halves to even")) == (MONEY(2), MONEY(4))
    assert ROUND(MONEY("-2.50"), 0) == MONEY(-3)                 # the default is still how spreadsheets round
    assert ROUND(2.5, 0) == 3 and ROUND(2.345, 2) == 2.35         # plain numbers round as before
    assert ROUND(2.5, 0, "halves to even") == 2
    assert ROUNDUP(MONEY("2.01"), 0) == MONEY(3) and ROUNDDOWN(MONEY("-2.99"), 0) == MONEY(-2)
    assert ROUND(Money("-0.004"), 2, "halves toward positive").text() == "0.00"  # never "-0.00"
    with pytest.raises(WrongValue, match="means different things for amounts below zero"):
        ROUND(MONEY("2.50"), 0, "halves up")
    with pytest.raises(WrongValue, match="doesn't know how to round"):
        ROUND(MONEY("2.50"), 0, "bankers")


def test_money_reads_and_writes_as_accounting_text():
    assert MONEY("1,234.56") == MONEY("$1,234.56") == CENTS(123456)
    assert MONEY("(250.00)") == MONEY("250.00-") == MONEY("-250") == MONEY(-250)
    assert MONEY(12.5) == MONEY("12.50")                          # a float counts as the digits it was written with
    assert as_text(MONEY("-1234.5")) == "-1,234.50"
    assert join_text("Fee: ", MONEY("33.95")) == "Fee: 33.95"
    assert MONEY("12.34").cents == 1234 and Money("1.005").amount == Decimal("1.005")
    for bad in ("12.345", "twelve", "1.2.3", ""):
        with pytest.raises(WrongValue):
            MONEY(bad)


def test_a_fraction_of_a_cent_is_never_saved_shown_or_turned_into_cents():
    fee = MONEY("1234.56") * Decimal("0.0275")
    assert fee == Money("33.9504")                                # working figures may run past the cent
    for use in (fee.text, lambda: fee.cents, fee.stored, lambda: as_text(fee)):
        with pytest.raises(WrongValue, match="whole number of cents"):
            use()
    with pytest.raises(WrongValue, match="0.30000000000000004"):
        MONEY(0.1 + 0.2)                                          # an inexact float is refused, not rounded quietly
    with pytest.raises(WrongValue, match="too large"):
        MONEY(1e16)


def test_money_doesnt_mix_with_plain_numbers_by_accident():
    with pytest.raises(WrongValue, match="Make it money first"):
        MONEY(5) + 1
    with pytest.raises(WrongValue, match="money by money"):
        MONEY(5) * MONEY(2)
    with pytest.raises(WrongValue, match="mixes money"):
        SUM([MONEY(1), 2])
    assert MONEY(10) / MONEY(4) == Decimal("2.5")
    assert AVERAGE([MONEY(1), MONEY(2)]) == MONEY("1.50")
    assert MONEY(1) > 0 and MONEY(0) == 0 and not MONEY(0)


def test_tables_keep_money_to_the_cent(tmp_path):
    assert _check_value("Charges", "amount", "Money", 12.5, set()) == MONEY("12.50")
    assert _check_value("Charges", "amount", "Currency", CENTS(310), set()) == MONEY("3.10")
    with pytest.raises(WrongValue, match="0.30000000000000004"):
        _check_value("Charges", "amount", "Money", 0.1 + 0.2, set())
    with pytest.raises(WrongValue, match="not 1.005"):
        _check_value("Charges", "amount", "Money", Money("1.005"), set())

    root = tmp_path / "charges"
    _write(root, {
        "panel.ww": 'panel for "charges"\norder: shared, rules, words, connectors, tables, actions, pages\n',
        "tables/charges.ww": """\
            about "Charges, kept on this device."

            table Charges
                id: AutoNumber
                merchant: Text
                amount: Money
            """,
        "actions/add_charge.ww": """\
            about "Save one charge."

            use Charges

            action add_charge(merchant: Text, amount: Money)
                touches: Charges
                only once per merchant

                add to Charges (merchant: merchant, amount: amount)
            """,
    })
    with wirewell.load(root) as project:
        project.add_charge("Lee porch", MONEY("1,234.56"))
    saved = json.loads((root / ".ww-data" / "tables" / "Charges.json").read_text(encoding="utf-8"))
    assert saved["rows"][0]["amount"] == {"money": "1234.56"}    # text, so no float ever touches it


# ---------------------------------------------------------------- text

def test_text_search_works_like_a_spreadsheet():
    assert FIND("MKT", "AMAZON MKTPL") == 8 and FIND("mkt", "AMAZON MKTPL") == 0
    assert SEARCH("mkt", "AMAZON MKTPL") == 8 and SEARCH("A", "AMAZON", 2) == 3
    assert CONTAINS("AMAZON MKTPL", "amazon") and not CONTAINS("Lee", "porch")
    assert STARTS_WITH("Amazon.com", "AMAZON") and ENDS_WITH("receipt.PDF", ".pdf")
    assert SUBSTITUTE("a-b-c", "-", " ") == "a b c" and SUBSTITUTE("a-b-c", "-", "+", 2) == "a-b+c"
    assert SPLIT("  03/14   AMAZON ") == ["03/14", "AMAZON"] and SPLIT("a,b,,c", ",") == ["a", "b", "", "c"]
    assert JOIN(["a", "b", 3], " & ") == "a & b & 3"


def test_parts_picks_named_pieces_out_of_a_line():
    template = "{month:digits}/{day:digits} {merchant} {amount:money}"
    line = PARTS("  03/14   AMAZON MKTPL*AB12   1,234.56 ", template)
    assert (line.month, line.day, line.merchant, line.amount) == ("03", "14", "AMAZON MKTPL*AB12", MONEY("1234.56"))
    assert PARTS("03/15 REFUND (25.00)", template).amount == MONEY(-25)
    assert PARTS("03/15 no amount here", template) is None        # the whole line has to fit
    assert PARTS("Invoice 0042 for 3 hours", "invoice {number:digits} for {hours:number} hours").number == "0042"
    assert PARTS("Total: {x}", "Total: {{{v:word}}}").v == "x"   # {{ and }} are braces
    with pytest.raises(WrongValue, match="doesn't know"):
        PARTS("x", "{a:date}")
    with pytest.raises(WrongValue, match="at least one"):
        PARTS("x", "no parts")


def test_a_project_uses_money_text_and_rounding_in_its_sheets(tmp_path):
    root = _fees(tmp_path)
    results = run_checks(root)
    assert results and all(r.passed for r in results), [(r.name, r.message) for r in results if not r.passed]


# ---------------------------------------------------------------- calling a project from Python

def test_python_calls_a_projects_formulas_with_exact_money(tmp_path):
    root = _fees(tmp_path)
    with wirewell.load(root) as fees:
        fee = fees.fee_for(wirewell.CENTS(123456), 275)
        assert isinstance(fee, wirewell.Money) and fee.cents == 3395
        assert fees.statement_line("03/14 AMAZON MKTPL 1,234.56") == MONEY("1234.56")
        with pytest.raises(AttributeError, match="no formula or action called `nothing`"):
            fees.nothing
        with pytest.raises(Exception, match="takes 2 values"):
            fees.fee_for(MONEY(1))


def test_python_cant_load_a_project_that_fails_inspection_or_skip_an_approval(tmp_path):
    root = _fees(tmp_path)
    (root / "rules" / "fees.ww").write_text("about \"Broken.\"\n\nformula f(n: Number) as Number\n    = n +\n",
                                            encoding="utf-8")
    with pytest.raises(wirewell.NotReady):
        wirewell.load(root).__enter__()

    root = _fees(tmp_path / "approval")
    _write(root, {
        "connectors/bank.ww": '''\
            """The bank. Hand-written connector (Python syntax)."""


            @uses(Net, MoveMoney)
            @errors(Timeout, Offline, Rejected)
            def send(plan: Plan) -> Receipt:
                return http.post("payments", plan)
            ''',
        "actions/pay.ww": """\
            about "Pay one fee."

            use bank

            action pay(amount: Money)
                touches: bank
                only once per amount

                ask a person to confirm amount
                try for up to 30 seconds
                    bank.send(amount)
                if it fails with Timeout, Offline
                    stop
            """,
    })
    panel = root / "panel.ww"
    panel.write_text(panel.read_text(encoding="utf-8") + 'breaker move money ON because "testing"\n'
                     'address bank "https://bank.example.com"\n', encoding="utf-8")
    with wirewell.load(root) as project:
        with pytest.raises(NotApproved):                          # no person to ask from Python: refused
            project.pay(MONEY(5))


FEES = """\
about "Card fees, worked out to the cent."

formula fee_for(amount: Money, basis_points: Number) as Money
    = ROUND(amount * basis_points / 10000, 2, "halves toward positive")

formula statement_line(line: Text) as Money
    let parts = PARTS(line, "{month:digits}/{day:digits} {merchant} {amount:money}")
    if parts is missing
        give back MONEY(0)
    give back parts.amount
"""

FEES_TEST = """\
about "Checks for rules/fees."

use fee_for, statement_line

check "fees round halves toward positive, to the cent"
    expect fee_for(MONEY("1,234.56"), 275) = MONEY("33.95")
    expect fee_for(MONEY("-0.90"), 5000) = MONEY("-0.45")
    expect fee_for(CENTS(-1), 5000) = CENTS(0)

check "a statement line gives its amount"
    expect statement_line("03/14 AMAZON MKTPL 1,234.56") = MONEY("1234.56")
    expect statement_line("03/15 REFUND (25.00)") = MONEY("-25")
    expect statement_line("not a charge") = MONEY(0)
    expect CONTAINS(LOWER("AMAZON MKTPL"), "mktpl")
"""


def _fees(tmp_path: Path) -> Path:
    root = tmp_path / "fees"
    return _write(root, {"panel.ww": 'panel for "fees"\norder: shared, rules, words, connectors, tables, actions, pages\n',
                         "rules/fees.ww": FEES, "rules/fees_test.ww": FEES_TEST})


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root
