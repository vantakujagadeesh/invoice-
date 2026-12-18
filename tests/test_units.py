"""Unit tests for the parts most likely to cause a wrong payment."""
import os
import sys
import tempfile
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("INVOICECHECK_DATA", tempfile.mkdtemp(prefix="ic-unit-"))

from invoicecheck.parse_rules import parse_date_token, last_amount, find_invoice_number  # noqa: E402
from invoicecheck.pipeline import _key, text_quality  # noqa: E402
from invoicecheck.checks import run_checks, HOLD  # noqa: E402


def test_unambiguous_dates():
    assert parse_date_token("2026-11-03") == ("2026-11-03", False)
    assert parse_date_token("25/12/2026") == ("2026-12-25", False)   # only DMY is possible
    assert parse_date_token("12/25/2026") == ("2026-12-25", False)   # only MDY is possible
    assert parse_date_token("3 Nov 2026") == ("2026-11-03", False)
    assert parse_date_token("Nov 3, 2026") == ("2026-11-03", False)


def test_ambiguous_slash_date_is_flagged():
    value, ambiguous = parse_date_token("05/03/2026")
    assert ambiguous is True and value == "2026-03-05"


def test_impossible_date_is_rejected():
    assert parse_date_token("2026-02-30") == (None, False)


def test_amounts_ignore_percentages_and_take_last_value():
    assert last_amount("VAT 19%   79.80") == Decimal("79.80")
    assert last_amount("Total (incl. 20%)  1,200.50") == Decimal("1200.50")


def test_invoice_number_with_spaces_is_kept():
    found = find_invoice_number(["Invoice No: INV 2026 0142"])
    assert found["value"] == "INV 2026 0142"


def test_duplicate_key_ignores_case_spacing_and_company_suffix():
    assert _key("INV 2026 0142") == _key("inv-2026-0142") == "inv20260142"
    assert _key("ACME Supplies Ltd") == _key("Acme Supplies Limited") == "acmesupplies"


def test_duplicate_always_holds_even_if_everything_else_passes():
    parsed = {"fields": {"vendor": {"value": "ACME"}, "invoice_number": {"value": "1"},
                         "invoice_date": {"value": "2026-01-01", "ambiguous": False},
                         "total": {"value": Decimal("10")}, "currency": "USD"},
              "line_items": [], "parse_warnings": []}
    out = run_checks(parsed, duplicate_of={"created_at": "x", "total": "10", "currency": "USD"})
    assert out["decision"] == HOLD


def test_text_quality_separates_clean_from_garbage():
    assert text_quality("Invoice No: INV-2026-0142 Total Due 595.10") > 0.9
    assert text_quality("a i % ve ot x oan Cs : 4 a a eee eo") < 0.6
