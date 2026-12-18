"""LLM-based invoice extractor using the Anthropic Messages API.

Only activates when BOTH env vars are set:
  ANTHROPIC_API_KEY       — the API key
  ALLOW_CLOUD_EXTRACTION=1 — explicit opt-in to sending data to a remote service

If either is absent, raises LLMUnavailable immediately.
"""
import json
import os
from decimal import Decimal, InvalidOperation

import httpx

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
MODEL = "claude-haiku-5-5"
MAX_TOKENS = 1024

SCHEMA_DESCRIPTION = """
Return ONLY valid JSON with exactly this schema (no markdown, no explanation):
{
  "vendor":         {"value": "...", "source": "exact quote from document"},
  "invoice_number": {"value": "...", "source": "exact quote from document"},
  "invoice_date":   {"value": "YYYY-MM-DD", "source": "exact quote from document"},
  "due_date":       {"value": "YYYY-MM-DD", "source": "exact quote from document"},
  "currency":       "USD",
  "subtotal":       {"value": "decimal string", "source": "exact quote from document"},
  "tax":            {"value": "decimal string", "source": "exact quote from document"},
  "total":          {"value": "decimal string", "source": "exact quote from document"},
  "line_items": [
    {
      "description": "...",
      "quantity": "decimal or null",
      "unit_price": "decimal or null",
      "amount": "decimal",
      "source": "exact quote from document"
    }
  ]
}

Rules:
- All "source" values must be verbatim text from the document (exact substring, any case).
- Dates must be in YYYY-MM-DD format.
- Decimal values must be plain decimal strings (e.g. "541.00"), no currency symbols.
- currency must be one of: USD, EUR, GBP, INR, or the detected currency code.
- If a field is not found, omit it entirely.
- null means the field was not present for that line item.
"""


class LLMUnavailable(Exception):
    """Raised when the required env vars are not set."""


class LLMExtractionError(Exception):
    """Raised when the LLM response cannot be parsed as valid JSON."""

    def __init__(self, reason, raw):
        super().__init__(f"LLM extraction failed ({reason})")
        self.reason = reason
        self.raw = raw


def _check_env():
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    allow = os.environ.get("ALLOW_CLOUD_EXTRACTION", "")
    if not api_key or allow != "1":
        raise LLMUnavailable(
            "LLM extraction requires both ANTHROPIC_API_KEY and ALLOW_CLOUD_EXTRACTION=1 to be set."
        )
    return api_key


def _to_decimal(text):
    if text is None:
        return None
    try:
        return Decimal(str(text).strip())
    except (InvalidOperation, TypeError):
        return None


def _source_in_doc(source, doc_text):
    """Return True if source appears as a case-insensitive substring of doc_text."""
    return source.lower() in doc_text.lower()


def extract(document_text):
    """Call the Anthropic API and return validated fields.

    Returns:
        {
            "fields": { field_name: {"value": ..., "source": ...}, ... },
            "line_items": [ {...}, ... ],
            "parse_warnings": [ str, ... ],
            "extractor": "llm",
        }

    Raises:
        LLMUnavailable  — if env vars are not set
        LLMExtractionError — if the response is not valid JSON
    """
    api_key = _check_env()

    prompt = (
        "You are an invoice data extraction assistant. "
        "Extract the following fields from the invoice document below.\n\n"
        f"{SCHEMA_DESCRIPTION}\n\n"
        "INVOICE DOCUMENT:\n"
        "---\n"
        f"{document_text}\n"
        "---"
    )

    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }

    response = httpx.post(ANTHROPIC_API_URL, headers=headers, json=body, timeout=30)
    response.raise_for_status()
    raw = response.json()["content"][0]["text"].strip()

    # Strip markdown code fences if present
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise LLMExtractionError("json_parse", raw)

    warnings = []
    fields = {}

    # Fields that have a value+source structure
    _field_names = ["vendor", "invoice_number", "invoice_date", "due_date",
                    "subtotal", "tax", "total"]

    for fname in _field_names:
        entry = data.get(fname)
        if not entry:
            continue
        if not isinstance(entry, dict):
            warnings.append(f"LLM: field '{fname}' has unexpected structure, discarded.")
            continue
        value = entry.get("value")
        source = entry.get("source", "")

        # Source verification: absent or empty source means no evidence — discard.
        if not source:
            warnings.append(
                f"LLM: field '{fname}' has no source quote, field discarded."
            )
            continue
        if not _source_in_doc(source, document_text):
            warnings.append(
                f"LLM: source for '{fname}' not found verbatim in document, field discarded."
            )
            continue

        # For decimal fields, convert and validate
        if fname in ("subtotal", "tax", "total"):
            dec = _to_decimal(value)
            if dec is None:
                warnings.append(f"LLM: cannot convert '{fname}' value '{value}' to decimal, discarded.")
                continue
            fields[fname] = {"value": dec, "source": source}
        else:
            # String fields (vendor, invoice_number, invoice_date, due_date)
            if value:
                fields[fname] = {"value": str(value), "source": source}

    # Currency is a bare string
    currency = data.get("currency")
    if currency and isinstance(currency, str):
        fields["currency"] = currency.strip().upper()

    # Line items
    line_items = []
    raw_items = data.get("line_items", [])
    if isinstance(raw_items, list):
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            source = item.get("source", "")
            # Absent or empty source means no evidence — discard.
            if not source:
                warnings.append(f"LLM: line item {idx} has no source quote, item discarded.")
                continue
            if not _source_in_doc(source, document_text):
                warnings.append(f"LLM: source for line item {idx} not found verbatim, item discarded.")
                continue

            amount = _to_decimal(item.get("amount"))
            if amount is None:
                warnings.append(f"LLM: line item {idx} has no valid amount, discarded.")
                continue

            qty = _to_decimal(item.get("quantity"))
            unit_price = _to_decimal(item.get("unit_price"))

            line_items.append({
                "description": str(item.get("description", "")).strip(),
                "quantity": qty,
                "unit_price": unit_price,
                "amount": amount,
                "source": source,
            })

    return {
        "fields": fields,
        "line_items": line_items,
        "parse_warnings": warnings,
        "extractor": "llm",
    }
