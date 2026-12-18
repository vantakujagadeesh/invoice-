"""Rule-based extraction of invoice fields from text.

This is the offline baseline. It is conservative: when a value is ambiguous
(for example 05/03/2026) it records a warning rather than silently picking one.
Each field keeps the line it came from so a clerk can see the evidence.
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

# Assumption for slash dates where both parts are <= 12. Flagged for review every time.
AMBIGUOUS_DATE_ORDER = "DMY"  # change to "MDY" if the council confirms US-style dates

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

AMOUNT = r"-?[£$€₹]?\s?\d[\d,]*(?:\.\d{1,2})?"
AMOUNT_RE = re.compile(AMOUNT)
CURRENCY_CODES = {"USD": ["$", "usd"], "EUR": ["€", "eur"], "GBP": ["£", "gbp"], "INR": ["₹", "inr", "rs."]}


def to_decimal(text):
    cleaned = re.sub(r"[£$€₹,\s]", "", text)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def last_amount(line):
    """Last money-like number on a line, ignoring percentages such as '18%'."""
    line = re.sub(r"\d+(?:\.\d+)?\s*%", " ", line)
    matches = AMOUNT_RE.findall(line)
    if not matches:
        return None
    return to_decimal(matches[-1])


def parse_date_token(token, order=AMBIGUOUS_DATE_ORDER):
    """Return (iso_date_or_None, ambiguous_bool) for one date string."""
    t = token.strip().rstrip(",.")
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return _safe_date(*map(int, m.groups())), False
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", t)
    if m:
        a, b, y = map(int, m.groups())
        if a > 12 and b <= 12:
            return _safe_date(y, b, a), False          # must be DD/MM
        if b > 12 and a <= 12:
            return _safe_date(y, a, b), False          # must be MM/DD
        if a == b:
            return _safe_date(y, a, b), False          # same either way
        day, mon = (a, b) if order == "DMY" else (b, a)
        return _safe_date(y, mon, day), True           # genuinely ambiguous
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,})\.?\s+(\d{4})", t)
    if m and m.group(2)[:3].lower() in MONTHS:
        return _safe_date(int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1))), False
    m = re.fullmatch(r"([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})", t)
    if m and m.group(1)[:3].lower() in MONTHS:
        return _safe_date(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2))), False
    return None, False


def _safe_date(y, m, d):
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


DATE_TOKEN = (r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}"
              r"|\d{1,2}\s+[A-Za-z]{3,}\.?\s+\d{4}|[A-Za-z]{3,}\.?\s+\d{1,2},?\s+\d{4}")
DATE_RE = re.compile(DATE_TOKEN)


def find_labelled_date(lines, label_pattern):
    """Find a date on a line matching label_pattern (or the line after it)."""
    label = re.compile(label_pattern, re.I)
    for i, line in enumerate(lines):
        if label.search(line):
            window = line[label.search(line).end():]
            candidates = [window] + ([lines[i + 1]] if i + 1 < len(lines) else [])
            for chunk in candidates:
                m = DATE_RE.search(chunk)
                if m:
                    value, ambiguous = parse_date_token(m.group(0))
                    if value:
                        return {"value": value, "ambiguous": ambiguous, "source": line.strip()}
    return None


def find_invoice_number(lines):
    pattern = re.compile(
        r"(?:invoice|inv|bill)\s*(?:no\.?|number|num\.?|#|id)?\s*[:#]?\s*"
        r"([A-Za-z]{0,6}[\-/]?[A-Za-z0-9][A-Za-z0-9\-/._]{1,30}(?:\s\d{2,}[A-Za-z0-9\-/._]*)*)", re.I)
    for line in lines:
        for m in pattern.finditer(line):
            token = m.group(1).strip(".-/")
            if re.search(r"\d", token) and token.lower() not in {"date", "due"}:
                return {"value": token, "source": line.strip()}
    return None


def find_vendor(lines):
    for line in lines:
        m = re.match(r"\s*(?:from|vendor|supplier|bill from|seller)\s*:\s*(.+)", line, re.I)
        if m and m.group(1).strip():
            return {"value": m.group(1).strip()[:120], "source": line.strip()}
    skip = re.compile(r"invoice|tax|date|bill to|ship|total|page|www\.|@|^\W*$", re.I)
    for line in lines:
        s = line.strip()
        if s and not skip.search(s) and re.search(r"[A-Za-z]{2,}", s):
            return {"value": re.sub(r"\s{2,}.*", "", s)[:120], "source": s, "weak": True}
    return None


def find_currency(text):
    lower = text.lower()
    found = set()
    for code, markers in CURRENCY_CODES.items():
        if code.lower() in lower or any(mk in text for mk in markers[:1]) or any(
                re.search(r"\b" + re.escape(mk) + r"\b", lower) for mk in markers[1:]):
            found.add(code)
    if len(found) == 1:
        return found.pop()
    return None if not found else "MIXED:" + ",".join(sorted(found))


def find_totals(lines):
    result = {"subtotal": None, "tax": [], "total": None}
    total_candidates = []
    for line in lines:
        low = line.lower()
        amount = last_amount(line)
        if amount is None:
            continue
        if re.search(r"sub[\s\-]?total|taxable\s+value", low):
            result["subtotal"] = result["subtotal"] or {"value": amount, "source": line.strip()}
        elif re.search(r"\b(tax|vat|gst|cgst|sgst|igst)\b", low):
            result["tax"].append({"value": amount, "source": line.strip()})
        elif re.search(r"\b(grand total|total due|amount due|balance due|amount payable|total amount|total)\b", low):
            strong = bool(re.search(r"grand total|total due|amount due|balance due|amount payable", low))
            total_candidates.append((0 if strong else 1, {"value": amount, "source": line.strip()}))
    if total_candidates:
        total_candidates.sort(key=lambda x: x[0])
        result["total"] = total_candidates[0][1]
    return result


ITEM_4COL = re.compile(
    r"^\s*(?P<desc>.*?[A-Za-z].*?)\s{1,}(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>" + AMOUNT + r")\s+(?P<amount>" + AMOUNT + r")\s*$")
ITEM_2COL = re.compile(r"^\s*(?P<desc>[A-Za-z][^\d]*?)\s{2,}(?P<amount>" + AMOUNT + r")\s*$")
TOTAL_LINE = re.compile(
    r"sub[\s\-]?total|taxable|\btotal\b|\btax\b|\bvat\b|\bgst\b|\bcgst\b|\bsgst\b|\bigst\b|amount due|balance due|payable|shipping|discount",
    re.I)
# Lines that end the item table: everything after them is totals.
TABLE_END = re.compile(r"sub[\s\-]?total|taxable\s+value|grand total|total due|amount due|balance due|^\s*total\b", re.I)


def find_line_items(lines):
    """Read rows between a table header and the totals block."""
    start = 0
    for i, line in enumerate(lines):
        low = line.lower()
        if "description" in low and ("qty" in low or "quantity" in low):
            start = i + 1
            break
    items, unreadable = [], []
    for line in lines[start:]:
        if TABLE_END.search(line):
            break
        if not line.strip() or TOTAL_LINE.search(line) or re.search(r"description|qty|quantity", line, re.I):
            continue
        m = ITEM_4COL.match(line)
        if m:
            items.append({
                "description": m.group("desc").strip(),
                "quantity": to_decimal(m.group("qty")),
                "unit_price": to_decimal(m.group("unit")),
                "amount": to_decimal(m.group("amount")),
                "source": line.strip(),
            })
            continue
        m = ITEM_2COL.match(line)
        if m:
            items.append({
                "description": m.group("desc").strip(),
                "quantity": None,
                "unit_price": None,
                "amount": to_decimal(m.group("amount")),
                "source": line.strip(),
            })
            continue
        if AMOUNT_RE.search(line) and re.search(r"[A-Za-z]", line):
            unreadable.append(line.strip())
    return items, unreadable


def find_bank_details(lines):
    """Extract bank payment details from invoice text lines.

    Returns a dict with keys sort_code, account_number, iban, bic.
    Any field that cannot be found is None.
    """
    sort_code = None
    account_number = None
    iban = None
    bic = None

    sort_code_re = re.compile(
        r"(?:sort[\s\-]?code|sort\s+no\.?)\s*[:\-]?\s*"
        r"(\d{2}[\-\s]?\d{2}[\-\s]?\d{2}|\d{6})",
        re.I,
    )
    account_re = re.compile(
        r"(?:account\s+(?:no\.?|number)|account)\s*[:\-]?\s*(\d{8})",
        re.I,
    )
    # IBAN: 2-letter country + 2 digits + up to 30 alphanumeric (may have spaces)
    iban_re = re.compile(
        r"\b([A-Z]{2}\d{2}[A-Z0-9]{1,30})\b",
    )
    # BIC/SWIFT: 4 letters (bank) + 2 letters (country) + 2 alphanumeric (location) + optional 3 alphanumeric (branch)
    bic_re = re.compile(
        r"\b([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b",
    )

    for line in lines:
        if sort_code is None:
            m = sort_code_re.search(line)
            if m:
                sort_code = re.sub(r"[\s\-]", "", m.group(1))
                # Normalise to XX-XX-XX
                if len(sort_code) == 6:
                    sort_code = f"{sort_code[:2]}-{sort_code[2:4]}-{sort_code[4:]}"

        if account_number is None:
            m = account_re.search(line)
            if m:
                account_number = m.group(1)

        if iban is None:
            # Strip internal spaces for the IBAN candidate
            stripped = re.sub(r"\s+", "", line)
            m = iban_re.search(stripped)
            if m:
                iban = m.group(1)

        if bic is None:
            m = bic_re.search(line)
            if m:
                bic = m.group(1)

    return {
        "sort_code": sort_code,
        "account_number": account_number,
        "iban": iban,
        "bic": bic,
    }


def parse_text(text):
    lines = [ln for ln in text.splitlines()]
    warnings = []
    fields = {}

    vendor = find_vendor(lines)
    fields["vendor"] = vendor
    fields["invoice_number"] = find_invoice_number(lines)
    inv_date = find_labelled_date(lines, r"invoice\s+date|date\s+of\s+issue|\bdated\b|^\s*date\b")
    due_date = find_labelled_date(lines, r"due\s+date|payment\s+due|due\s+by|due\s+on")
    fields["invoice_date"] = inv_date
    fields["due_date"] = due_date
    # Ambiguous dates are reported by the checks, which know whether they block approval.
    totals = find_totals(lines)
    fields["subtotal"] = totals["subtotal"]
    fields["total"] = totals["total"]
    fields["tax"] = {"value": sum((t["value"] for t in totals["tax"]), Decimal("0")),
                     "source": "; ".join(t["source"] for t in totals["tax"])} if totals["tax"] else None

    fields["currency"] = find_currency(text)
    items, unreadable = find_line_items(lines)
    if unreadable:
        warnings.append(f"{len(unreadable)} line(s) look like items but could not be read, e.g. "
                        + " | ".join(u[:60] for u in unreadable[:2]))

    return {"fields": fields, "line_items": items, "parse_warnings": warnings}
