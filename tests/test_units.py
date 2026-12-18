"""Unit tests for the parts most likely to cause a wrong payment."""
import os
import sys
import tempfile
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("INVOICECHECK_DATA", tempfile.mkdtemp(prefix="ic-unit-"))

from invoicecheck.parse_rules import parse_date_token, last_amount, find_invoice_number, find_bank_details  # noqa: E402
from invoicecheck.pipeline import _key, text_quality, find_near_duplicates  # noqa: E402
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


# --- Phase 2 tests ---

def test_find_near_duplicates_edit_distance_1(tmp_path):
    """An invoice number that differs by one character triggers a near-duplicate REVIEW."""
    import sqlite3, json
    from datetime import datetime, timezone

    # Patch DATA_DIR to a temp DB so we don't pollute any real register.
    db_path = str(tmp_path / "register.db")
    import invoicecheck.pipeline as pipe
    original_db = pipe.DB_PATH
    original_dir = pipe.DATA_DIR
    pipe.DB_PATH = db_path
    pipe.DATA_DIR = str(tmp_path)
    try:
        # Seed the DB with one invoice.
        con = sqlite3.connect(db_path)
        con.execute("""CREATE TABLE invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_hash TEXT NOT NULL,
            original_name TEXT,
            vendor TEXT, vendor_key TEXT,
            invoice_number TEXT, number_key TEXT,
            total TEXT, currency TEXT,
            decision TEXT, result_json TEXT,
            created_at TEXT NOT NULL,
            sort_code TEXT, account_number TEXT, iban TEXT, bic TEXT)""")
        created = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        result_json = json.dumps({
            "fields": {"invoice_date": {"value": "2026-03-01"}},
        })
        # Use pipe._key to compute the correct vendor_key
        vk = pipe._key("ACME Ltd")
        nk = pipe._key("INV-2026-001")
        con.execute(
            "INSERT INTO invoices (file_hash, vendor, vendor_key, invoice_number, number_key, "
            "total, currency, decision, result_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("aaaa", "ACME Ltd", vk, "INV-2026-001", nk,
             "500.00", "GBP", "SAFE", result_json, created))
        con.commit()
        con.close()

        # Invoice with number differing by 1 character (INV-2026-002 vs INV-2026-001 -> distance 1)
        matches = pipe.find_near_duplicates(
            "ACME Ltd", "INV-2026-002", Decimal("500.00"), "2026-03-05", "bbbb"
        )
        assert len(matches) >= 1, "Expected at least one near-duplicate match"
        # Verify none are flagged as exact (different number_key)
        assert any("edit distance 1" in m["reason"] for m in matches), \
            f"Expected edit-distance reason, got: {[m['reason'] for m in matches]}"
    finally:
        pipe.DB_PATH = original_db
        pipe.DATA_DIR = original_dir


def test_find_bank_details_sort_code_and_iban():
    """find_bank_details correctly extracts a sort code and an IBAN."""
    lines = [
        "Sort Code: 20-00-00",
        "Account Number: 12345678",
        "IBAN: GB29NWBK60161331926819",
        "BIC: NWBKGB2L",
    ]
    result = find_bank_details(lines)
    assert result["sort_code"] == "20-00-00", f"Got sort_code={result['sort_code']!r}"
    assert result["account_number"] == "12345678", f"Got account_number={result['account_number']!r}"
    assert result["iban"] == "GB29NWBK60161331926819", f"Got iban={result['iban']!r}"
    assert result["bic"] == "NWBKGB2L", f"Got bic={result['bic']!r}"
