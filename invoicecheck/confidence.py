"""Per-field confidence scoring.

Each field gets a 0.0–1.0 score based on the rules that apply to it.
The overall invoice confidence is the average of its field scores.

Rules applied (all that are relevant are averaged):
  verbatim      — 1.0 if the value appears verbatim in the document, 0.5 otherwise
  cross-check   — 1.0 if the field passed its arithmetic cross-check, 0.4 if it failed
  extractor-agreement — 1.0 if both extractors agree, 0.5 if only one ran

Confidence never changes a REVIEW decision to SAFE. That is enforced in checks.py
(the final decision is determined purely by check statuses, not by confidence).
"""
from decimal import Decimal

TOLERANCE = Decimal("0.01")

# Check names from checks.py that relate to each field
_FIELD_CHECK_MAP = {
    "vendor": {"vendor"},
    "invoice_number": {"invoice_number"},
    "invoice_date": {"invoice_date"},
    "due_date": {"due_date"},
    "total": {"total", "subtotal_tax_total", "items_to_total"},
    "subtotal": {"items_to_subtotal", "subtotal_tax_total"},
    "tax": {"subtotal_tax_total"},
    "currency": {"currency"},
}


def _value_str(val):
    """Normalise a field value to a comparable string."""
    if val is None:
        return None
    if isinstance(val, Decimal):
        return str(val.normalize())
    return str(val).strip().lower()


def _verbatim_score(field_value, document_text):
    """1.0 if the value appears as a substring of document_text, 0.5 otherwise."""
    if not field_value or not document_text:
        return 0.5
    s = str(field_value).strip()
    if not s:
        return 0.5
    return 1.0 if s.lower() in document_text.lower() else 0.5


def _cross_check_score(field_name, check_results):
    """1.0 if all relevant checks passed, 0.4 if any failed, None if no relevant checks."""
    related = _FIELD_CHECK_MAP.get(field_name, set())
    if not related or not check_results:
        return None
    relevant = [c for c in check_results if c.get("name") in related]
    if not relevant:
        return None
    all_safe = all(c.get("status") == "SAFE" for c in relevant)
    return 1.0 if all_safe else 0.4


def _agreement_score(field_name, rule_fields, llm_fields):
    """1.0 if both extractors agree (within tolerance for decimals), 0.5 if only one ran."""
    if not rule_fields or not llm_fields:
        return 0.5  # only one extractor ran

    rule_entry = rule_fields.get(field_name)
    llm_entry = llm_fields.get(field_name)

    if not rule_entry or not llm_entry:
        return 0.5  # one extractor did not find this field

    r_val = rule_entry.get("value") if isinstance(rule_entry, dict) else rule_entry
    l_val = llm_entry.get("value") if isinstance(llm_entry, dict) else llm_entry

    if r_val is None or l_val is None:
        return 0.5

    # Decimal comparison with tolerance
    if isinstance(r_val, Decimal) or isinstance(l_val, Decimal):
        try:
            r_dec = Decimal(str(r_val))
            l_dec = Decimal(str(l_val))
            return 1.0 if abs(r_dec - l_dec) <= TOLERANCE else 0.5
        except Exception:
            pass

    # String comparison (case-insensitive)
    return 1.0 if str(r_val).strip().lower() == str(l_val).strip().lower() else 0.5


def compute_confidence(field_name, field_value, document_text, check_results,
                       rule_fields=None, llm_fields=None):
    """Return a confidence score (0.0–1.0) for one field.

    Parameters
    ----------
    field_name    : str — name of the field (e.g. "vendor")
    field_value   : the extracted value (Decimal, str, etc.)
    document_text : str — full document text
    check_results : list of check dicts from checks.py run_checks
    rule_fields   : dict of fields from the rule-based extractor (or None)
    llm_fields    : dict of fields from the LLM extractor (or None)
    """
    scores = []

    # Verbatim score always applies
    scores.append(_verbatim_score(field_value, document_text))

    # Cross-check score when relevant checks exist
    cc = _cross_check_score(field_name, check_results)
    if cc is not None:
        scores.append(cc)

    # Agreement score when both extractors ran
    if rule_fields is not None and llm_fields is not None:
        scores.append(_agreement_score(field_name, rule_fields, llm_fields))

    return round(sum(scores) / len(scores), 3) if scores else 0.5


def add_confidence_to_fields(fields, document_text, check_results,
                             rule_fields=None, llm_fields=None):
    """Return a copy of fields with a 'confidence' key added to each field dict.

    Fields that are plain scalars (e.g. currency) are left as-is.
    """
    result = {}
    for name, entry in fields.items():
        if not isinstance(entry, dict):
            result[name] = entry
            continue
        value = entry.get("value")
        score = compute_confidence(name, value, document_text, check_results,
                                   rule_fields=rule_fields, llm_fields=llm_fields)
        result[name] = {**entry, "confidence": score}
    return result
