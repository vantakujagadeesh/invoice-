"""Glue: file -> text -> fields -> duplicate lookup -> checks -> stored record."""
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal

from . import checks as checks_mod
from .confidence import add_confidence_to_fields
from .extract import extract_text, ExtractionError
from .parse_rules import parse_text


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


def _conn():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_hash TEXT NOT NULL,
        original_name TEXT,
        vendor TEXT, vendor_key TEXT,
        invoice_number TEXT, number_key TEXT,
        total TEXT, currency TEXT,
        decision TEXT, result_json TEXT,
        created_at TEXT NOT NULL)""")
    return con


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
    dup = find_duplicate(vendor, number, file_hash) if vendor and number else None

    outcome = checks_mod.run_checks(parsed, duplicate_of=dup)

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
        "extraction_method": extraction_method,
        "extractor": "llm" if llm_parsed else "rules",
        "llm_available": llm_avail,
        "fields": f_with_conf,
        "line_items": parsed["line_items"],
        "decision": outcome["decision"],
        "decision_text": outcome["decision_text"],
        "checks": outcome["checks"],
        "created_at": created,
        "note": None,
    }
    result = _jsonable(result)

    with _conn() as con:
        cur = con.execute(
            """INSERT INTO invoices (file_hash, original_name, vendor, vendor_key, invoice_number, number_key,
               total, currency, decision, result_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (file_hash, original_name, vendor, _key(vendor), number, _key(number),
             str(total) if total is not None else None, currency if currency and "MIXED" not in currency else None,
             outcome["decision"], json.dumps(result), created))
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
            "SELECT id, original_name, vendor, invoice_number, total, currency, decision, created_at "
            "FROM invoices ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
