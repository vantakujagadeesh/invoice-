"""Glue: file -> text -> fields -> duplicate lookup -> checks -> stored record."""
import hashlib
import json
import os
import re
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal

from . import checks as checks_mod
from .confidence import add_confidence_to_fields
from .db import get_conn as _db_get_conn
from .extract import extract_text, ExtractionError
from .parse_rules import parse_text, find_bank_details
from .vendor import suggest_canonical


SHORT_WORDS = {"no", "ltd", "to", "of", "an", "by", "on", "in", "is", "at", "vat", "gst", "qty", "due",
               "pvt", "inc", "co", "us", "rs", "eur", "usd", "gbp", "inr", "the", "and", "for", "tax", "sum"}


def text_quality(text):
    """Share of whitespace-separated tokens that look like readable text or numbers.
    A token counts as readable if it has a run of 3+ letters, a number of 2+ characters,
    or is a common short word. Poor OCR produces many single letters and symbols."""
    tokens = text.split()
    if not tokens:
        return 0.0

    def readable(t):
        core = t.strip(".,:;()[]%")
        if core.lower() in SHORT_WORDS:
            return True
        if re.search(r"\d.*\d|\d[A-Za-z]|[A-Za-z]\d", core):
            return True            # numbers and codes such as 0142, INV-2026
        return bool(re.search(r"[A-Za-z]{3,}", core))

    return sum(1 for t in tokens if readable(t)) / len(tokens)


DATA_DIR = os.environ.get("INVOICECHECK_DATA", os.path.join(os.path.dirname(__file__), "..", "data"))
DB_PATH = os.path.join(DATA_DIR, "register.db")


def _store_pages(pdf_path, file_hash):
    """Render PDF pages as PNGs and copy the original PDF to data/pages/<hash>/.

    Only called when STORE_PAGES=1 env var is set. Silently skips non-PDF files
    or if pdftoppm is not available.
    """
    import shutil
    import subprocess

    ext = os.path.splitext(pdf_path)[1].lower()
    if ext != ".pdf":
        return
    pages_dir = os.path.join(DATA_DIR, "pages", file_hash)
    os.makedirs(pages_dir, exist_ok=True)
    # Copy original PDF.
    original_dest = os.path.join(pages_dir, "original.pdf")
    if not os.path.exists(original_dest):
        shutil.copy2(pdf_path, original_dest)
    # Render pages with pdftoppm.
    page_prefix = os.path.join(pages_dir, "page")
    try:
        subprocess.run(
            ["pdftoppm", "-r", "150", "-png", pdf_path, page_prefix],
            check=True, capture_output=True, timeout=60,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        pass  # pdftoppm not available or failed — degrade silently


def _conn():
    """Return a DB connection. Delegates to db.py which handles migrations."""
    # Keep DATA_DIR/DB_PATH in sync with db.py's view of the world.
    from . import db as _db_mod
    _db_mod.DATA_DIR = DATA_DIR
    _db_mod.SQLITE_PATH = DB_PATH
    conn = _db_get_conn()
    # Ensure migrations have run (idempotent).
    from .db import apply_migrations
    apply_migrations(conn)
    return conn


def _key(s):
    if not s:
        return None
    s = re.sub(r"\b(inc|ltd|llc|limited|pvt|private|co|corp|company)\b\.?", "", s.lower())
    key = re.sub(r"[^a-z0-9]", "", s)
    return key or None


def find_duplicate(vendor, invoice_number, file_hash):
    """Most recent earlier record with the same vendor and invoice number but a different file."""
    vk, nk = _key(vendor), _key(invoice_number)
    if not vk or not nk:
        return None
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM invoices WHERE vendor_key=? AND number_key=? AND file_hash<>? ORDER BY id DESC LIMIT 1",
            (vk, nk, file_hash)).fetchone()
    return dict(row) if row else None


def find_near_duplicates(vendor, invoice_number, amount, invoice_date, file_hash):
    """Find near-duplicate invoices for the same vendor.

    Flags a REVIEW (not HOLD) match when ANY of:
    - Same vendor, same amount, same invoice date (different invoice number, within ±3 days).
    - Same vendor, invoice number Levenshtein edit distance <= 2.

    Returns a list of dicts, each with id, reason, and invoice details.
    """
    from Levenshtein import distance as levenshtein_distance
    from datetime import date, timedelta

    vk = _key(vendor)
    if not vk:
        return []

    matches = []
    seen_ids = set()

    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM invoices WHERE vendor_key=? AND file_hash<>? ORDER BY id DESC",
            (vk, file_hash)).fetchall()

    for row in rows:
        row = dict(row)
        row_id = row["id"]
        # Skip exact duplicates — those are handled by find_duplicate as HOLD.
        if _key(row.get("invoice_number")) == _key(invoice_number) and _key(invoice_number):
            continue

        # Check 1: same amount + same invoice date (within ±3 days)
        if amount is not None and invoice_date:
            row_total = row.get("total")
            row_result = json.loads(row["result_json"]) if row.get("result_json") else {}
            row_date_str = None
            if row_result.get("fields", {}).get("invoice_date"):
                row_date_str = row_result["fields"]["invoice_date"].get("value")
            if row_total is not None and row_date_str:
                try:
                    row_amount = Decimal(str(row_total))
                    row_date = date.fromisoformat(row_date_str)
                    cur_date = date.fromisoformat(invoice_date)
                    if row_amount == Decimal(str(amount)) and abs((row_date - cur_date).days) <= 3:
                        if row_id not in seen_ids:
                            seen_ids.add(row_id)
                            matches.append({
                                "id": row_id,
                                "vendor": row.get("vendor"),
                                "invoice_number": row.get("invoice_number"),
                                "total": row.get("total"),
                                "created_at": row.get("created_at"),
                                "reason": (
                                    f"same vendor, same amount ({amount}), "
                                    f"invoice date within 3 days (#{row_id} dated {row_date_str})"
                                ),
                            })
                except (ValueError, Exception):
                    pass

        # Check 2: invoice number edit distance <= 2
        if invoice_number and row.get("invoice_number"):
            dist = levenshtein_distance(invoice_number, row["invoice_number"])
            if dist <= 2 and row_id not in seen_ids:
                seen_ids.add(row_id)
                matches.append({
                    "id": row_id,
                    "vendor": row.get("vendor"),
                    "invoice_number": row.get("invoice_number"),
                    "total": row.get("total"),
                    "created_at": row.get("created_at"),
                    "reason": (
                        f"same vendor, invoice number "
                        f"'{invoice_number}' vs '{ row['invoice_number']}' "
                        f"(edit distance {dist})"
                    ),
                })

    return matches


def _find_same_file(file_hash):
    with _conn() as con:
        row = con.execute("SELECT * FROM invoices WHERE file_hash=? ORDER BY id DESC LIMIT 1", (file_hash,)).fetchone()
    return dict(row) if row else None


def _jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj


def _llm_available():
    """Return True when both env vars needed for LLM extraction are set."""
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("ALLOW_CLOUD_EXTRACTION") == "1"


def process_file(path, original_name):
    """Process one uploaded file. Returns a dict ready to show and to store."""
    with open(path, "rb") as fh:
        file_hash = hashlib.sha256(fh.read()).hexdigest()

    previous = _find_same_file(file_hash)
    if previous:
        result = json.loads(previous["result_json"])
        result["note"] = f"This exact file was already processed on {previous['created_at']}. Showing the stored result."
        result["id"] = previous["id"]
        return result

    try:
        text, method = extract_text(path)
    except ExtractionError as exc:
        return {"error": str(exc), "decision": checks_mod.REVIEW,
                "decision_text": "Could not read this file. A human must process it."}

    # --- STORE_PAGES: render PDF pages as PNGs if env var is set (Task 12) ---
    if os.environ.get("STORE_PAGES") == "1":
        _store_pages(path, file_hash)

    parsed = parse_text(text)
    if method == "ocr":
        parsed["ocr_quality"] = round(text_quality(text), 2)

    # --- LLM extraction (optional) ---
    llm_parsed = None
    llm_warnings = []
    extraction_method = method
    llm_avail = _llm_available()

    if llm_avail:
        try:
            from . import llm_extract
            llm_parsed = llm_extract.extract(text)
            extraction_method = "llm+rules"
        except Exception as exc:
            # LLMUnavailable should not happen here (we checked), but handle defensively.
            # LLMExtractionError adds a warning and falls back to rules only.
            from .llm_extract import LLMUnavailable, LLMExtractionError
            if isinstance(exc, LLMUnavailable):
                pass  # silent fallback
            elif isinstance(exc, LLMExtractionError):
                llm_warnings.append(f"LLM extraction failed: {exc}")
            else:
                llm_warnings.append(f"LLM extraction error: {exc}")

    # Merge parse warnings
    if llm_warnings:
        parsed.setdefault("parse_warnings", []).extend(llm_warnings)
    if llm_parsed:
        parsed.setdefault("parse_warnings", []).extend(llm_parsed.get("parse_warnings", []))

    f = parsed["fields"]
    rule_fields = f  # always present
    llm_fields = llm_parsed["fields"] if llm_parsed else None

    vendor = f["vendor"]["value"] if f.get("vendor") else None
    number = f["invoice_number"]["value"] if f.get("invoice_number") else None
    amount = f["total"]["value"] if f.get("total") else None
    invoice_date = f["invoice_date"]["value"] if f.get("invoice_date") else None

    dup = find_duplicate(vendor, number, file_hash) if vendor and number else None

    # --- Near-duplicate detection (Task 4) ---
    near_dups = find_near_duplicates(vendor, number, amount, invoice_date, file_hash) if vendor else []

    # --- Bank-detail extraction (Task 5) ---
    lines = text.splitlines()
    bank_details = find_bank_details(lines)

    # Compare bank details with the most recent invoice from the same vendor.
    bank_change = None
    vk = _key(vendor)
    if vk and any(bank_details[k] for k in bank_details):
        with _conn() as con:
            prev_row = con.execute(
                "SELECT * FROM invoices WHERE vendor_key=? AND file_hash<>? ORDER BY id DESC LIMIT 1",
                (vk, file_hash)).fetchone()
        if prev_row:
            prev_row = dict(prev_row)
            prev_id = prev_row["id"]
            for field in ("sort_code", "account_number", "iban", "bic"):
                new_val = bank_details.get(field)
                old_val = prev_row.get(field)
                if new_val and old_val and new_val != old_val:
                    bank_change = {
                        "prev_invoice_id": prev_id,
                        "field": field,
                        "old": old_val,
                        "new": new_val,
                    }
                    break  # report the first differing field

    # --- Vendor canonical suggestion (Task 6) ---
    vendor_canonical_suggestion = None
    if vendor:
        with _conn() as con:
            existing_rows = con.execute(
                "SELECT DISTINCT vendor FROM invoices WHERE vendor IS NOT NULL"
            ).fetchall()
        existing_vendors = [r["vendor"] for r in existing_rows if r["vendor"]]
        vendor_canonical_suggestion = suggest_canonical(vendor, existing_vendors)

    outcome = checks_mod.run_checks(
        parsed,
        duplicate_of=dup,
        near_duplicates=near_dups if near_dups else None,
        bank_detail_change=bank_change,
    )

    # --- Confidence scoring ---
    f_with_conf = add_confidence_to_fields(
        f, text, outcome["checks"],
        rule_fields=rule_fields,
        llm_fields=llm_fields,
    )

    total = f["total"]["value"] if f.get("total") else None
    currency = f.get("currency")

    created = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    result = {
        "original_name": original_name,
        "file_hash": file_hash,
        "extraction_method": extraction_method,
        "extractor": "llm" if llm_parsed else "rules",
        "llm_available": llm_avail,
        "fields": f_with_conf,
        "line_items": parsed["line_items"],
        "decision": outcome["decision"],
        "decision_text": outcome["decision_text"],
        "checks": outcome["checks"],
        "near_duplicates": near_dups,
        "bank_detail_change": bank_change,
        "vendor_canonical_suggestion": vendor_canonical_suggestion,
        "created_at": created,
        "note": None,
    }
    result = _jsonable(result)

    with _conn() as con:
        cur = con.execute(
            """INSERT INTO invoices (file_hash, original_name, vendor, vendor_key, invoice_number, number_key,
               total, currency, decision, result_json, created_at,
               sort_code, account_number, iban, bic) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (file_hash, original_name, vendor, _key(vendor), number, _key(number),
             str(total) if total is not None else None, currency if currency and "MIXED" not in currency else None,
             outcome["decision"], json.dumps(result), created,
             bank_details.get("sort_code"), bank_details.get("account_number"),
             bank_details.get("iban"), bank_details.get("bic")))
        result["id"] = cur.lastrowid
        con.execute("UPDATE invoices SET result_json=? WHERE id=?", (json.dumps(result), result["id"]))
    return result


def get_invoice(invoice_id):
    with _conn() as con:
        row = con.execute("SELECT result_json FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    return json.loads(row["result_json"]) if row else None


def recent(limit=20):
    with _conn() as con:
        rows = con.execute(
            "SELECT id, original_name, vendor, invoice_number, total, currency, decision, status, created_at "
            "FROM invoices ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
