"""Deterministic checks that decide whether an invoice is safe to approve.

The AI (or rule parser) only proposes values. These checks decide.
Outcomes:
  HOLD    - a likely duplicate of an invoice already processed. Do not pay.
  REVIEW  - something is missing, inconsistent or ambiguous. A human must look.
  SAFE    - every automated check passed. A clerk still confirms the fields.
"""
from datetime import date, datetime
from decimal import Decimal

from .parse_rules import AMBIGUOUS_DATE_ORDER

TOLERANCE = Decimal("0.01")
OCR_MIN_QUALITY = 0.6  # below this, OCR text is treated as unreadable

HOLD = "HOLD"
REVIEW = "REVIEW"
SAFE = "SAFE"

DECISION_TEXT = {
    HOLD: "Hold: possible duplicate payment",
    REVIEW: "Needs a human look",
    SAFE: "Safe to approve (automated checks passed)",
}


def _check(name, status, message):
    return {"name": name, "status": status, "message": message}


def _close(a, b):
    return abs(a - b) <= TOLERANCE


def run_checks(parsed, duplicate_of=None, near_duplicates=None, bank_detail_change=None, today=None):
    """parsed: output of parse_rules.parse_text or the LLM extractor.
    duplicate_of: an earlier invoice record with the same vendor and number, or None.
    near_duplicates: list of near-duplicate invoice dicts, or None.
    bank_detail_change: dict with keys prev_invoice_id, field, old, new — or None.
    Returns {"decision": ..., "checks": [...]}."""
    today = today or date.today()
    f = parsed["fields"]
    items = parsed.get("line_items", [])
    checks = []

    # Duplicate first: it is the most important outcome for the council.
    if duplicate_of:
        checks.append(_check(
            "duplicate", HOLD,
            f"Same vendor and invoice number already processed (file {duplicate_of['created_at']}, "
            f"total {duplicate_of['total']} {duplicate_of['currency'] or ''}). Check before paying."))

    # Near-duplicate: same vendor with similar amount+date or similar invoice number.
    if near_duplicates:
        for nd in near_duplicates:
            reason = nd.get("reason", "")
            ref_id = nd.get("id", "?")
            msg = f"Near-duplicate of invoice #{ref_id}: {reason}"
            checks.append(_check("near_duplicate", REVIEW, msg))

    # Bank-detail change: possible payment-redirect fraud.
    if bank_detail_change:
        prev_id = bank_detail_change.get("prev_invoice_id", "?")
        checks.append(_check(
            "bank_detail_change", REVIEW,
            f"possible payment-redirect fraud — bank details differ from invoice #{prev_id}"))

    # A scan that OCR could not read is never safe, whatever the fields say.
    quality = parsed.get("ocr_quality")
    if quality is not None and quality < OCR_MIN_QUALITY:
        checks.append(_check("scan_quality", REVIEW,
                             f"The scan is too poor to read reliably (text quality {quality:.0%}). Process by hand."))

    # Presence of required fields
    vendor = f.get("vendor")
    if not vendor:
        checks.append(_check("vendor", REVIEW, "Vendor name not found."))
    elif vendor.get("weak"):
        # Taken from the top of the page, not from a labelled field. Shown for confirmation, does not block.
        checks.append(_check("vendor", SAFE, f"Vendor taken from the top of the page: “{vendor['value']}”. Confirm it."))
    else:
        checks.append(_check("vendor", SAFE, f"Vendor: {vendor['value']}"))

    if not f.get("invoice_number"):
        checks.append(_check("invoice_number", REVIEW, "Invoice number not found. Duplicate check cannot run."))
    else:
        checks.append(_check("invoice_number", SAFE, f"Invoice number: {f['invoice_number']['value']}"))

    inv_date = f.get("invoice_date")
    if not inv_date or not inv_date.get("value"):
        checks.append(_check("invoice_date", REVIEW, "Invoice date not found or not readable."))
    else:
        d = date.fromisoformat(inv_date["value"])
        if d > today:
            checks.append(_check("invoice_date", REVIEW, f"Invoice date {d} is in the future."))
        elif inv_date.get("ambiguous"):
            checks.append(_check("invoice_date", REVIEW,
                                 f"Invoice date reads as {d} (assumed {AMBIGUOUS_DATE_ORDER}), but could also be day/month swapped."))
        else:
            checks.append(_check("invoice_date", SAFE, f"Invoice date: {d}"))

    due = f.get("due_date")
    if due and due.get("value") and inv_date and inv_date.get("value"):
        if date.fromisoformat(due["value"]) < date.fromisoformat(inv_date["value"]):
            checks.append(_check("due_date", REVIEW, "Due date is before the invoice date."))
        elif due.get("ambiguous"):
            checks.append(_check("due_date", REVIEW, f"Due date reads as {due['value']} (assumed {AMBIGUOUS_DATE_ORDER}), but could be day/month swapped."))
        else:
            checks.append(_check("due_date", SAFE, f"Due date: {due['value']}"))

    total = f.get("total")
    total_val = total["value"] if total else None
    if total_val is None:
        checks.append(_check("total", REVIEW, "Total amount not found."))
    elif total_val <= 0:
        checks.append(_check("total", REVIEW, f"Total is {total_val}. Credit notes and zero totals need a human."))
    else:
        checks.append(_check("total", SAFE, f"Total: {total_val}"))

    currency = f.get("currency")
    if not currency:
        checks.append(_check("currency", REVIEW, "Currency not found."))
    elif currency.startswith("MIXED"):
        checks.append(_check("currency", REVIEW, f"More than one currency appears ({currency[6:]})."))
    else:
        checks.append(_check("currency", SAFE, f"Currency: {currency}"))

    # Arithmetic
    bad_lines = []
    for it in items:
        if it["quantity"] is not None and it["unit_price"] is not None:
            expected = (it["quantity"] * it["unit_price"]).quantize(Decimal("0.01"))
            if not _close(expected, it["amount"]):
                bad_lines.append(f"“{it['description'][:40]}”: {it['quantity']} × {it['unit_price']} = {expected}, shown {it['amount']}")
    if bad_lines:
        checks.append(_check("line_arithmetic", REVIEW, "Quantity × price does not match line amount: " + "; ".join(bad_lines[:3])))
    elif items:
        checks.append(_check("line_arithmetic", SAFE, f"{len(items)} line item(s) read; quantity × price matches where shown."))
    else:
        checks.append(_check("line_items", REVIEW, "No line items could be read. Totals cannot be cross-checked."))

    items_sum = sum((it["amount"] for it in items if it["amount"] is not None), Decimal("0"))
    subtotal = f.get("subtotal")
    tax = f.get("tax")
    tax_val = tax["value"] if tax else Decimal("0")

    if items and subtotal:
        if _close(items_sum, subtotal["value"]):
            checks.append(_check("items_to_subtotal", SAFE, f"Line items sum to subtotal {subtotal['value']}."))
        else:
            checks.append(_check("items_to_subtotal", REVIEW,
                                 f"Line items sum to {items_sum} but subtotal shows {subtotal['value']}."))
    if subtotal and total_val is not None:
        expected_total = subtotal["value"] + tax_val
        if _close(expected_total, total_val):
            checks.append(_check("subtotal_tax_total", SAFE, f"Subtotal {subtotal['value']} + tax {tax_val} = total {total_val}."))
        else:
            checks.append(_check("subtotal_tax_total", REVIEW,
                                 f"Subtotal {subtotal['value']} + tax {tax_val} = {expected_total}, but total shows {total_val}. "
                                 "Discounts, shipping or extra charges may be missing."))
    elif items and total_val is not None and not subtotal:
        if _close(items_sum + tax_val, total_val):
            checks.append(_check("items_to_total", SAFE, f"Line items plus tax equal total {total_val}."))
        else:
            checks.append(_check("items_to_total", REVIEW,
                                 f"Line items plus tax give {items_sum + tax_val}, total shows {total_val}."))

    for w in parsed.get("parse_warnings", []):
        checks.append(_check("reading", REVIEW, w))

    statuses = {c["status"] for c in checks}
    if HOLD in statuses:
        decision = HOLD
    elif REVIEW in statuses:
        decision = REVIEW
    else:
        decision = SAFE
    return {"decision": decision, "decision_text": DECISION_TEXT[decision], "checks": checks}
