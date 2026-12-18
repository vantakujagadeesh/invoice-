"""Fuzzy vendor name matching using rapidfuzz.

suggest_canonical returns the best matching known vendor name if the
similarity score (WRatio) is 85 or higher, otherwise None.
The comparison is case-insensitive.
"""
from __future__ import annotations

from rapidfuzz import fuzz, process


SIMILARITY_THRESHOLD = 85


def suggest_canonical(vendor_name: str, existing_vendors: list) -> "str | None":
    """Return the best-matching name from existing_vendors if WRatio >= 85%, else None.

    vendor_name is the extracted name from the current invoice.
    existing_vendors is a list of vendor names already in the register.
    Names that are identical (after normalising case) are excluded from the
    suggestion so that an exact match does not produce a spurious note.
    """
    if not vendor_name or not existing_vendors:
        return None

    # Exclude the exact same string (case-insensitive) from candidates.
    candidates = [v for v in existing_vendors if v.lower() != vendor_name.lower()]
    if not candidates:
        return None

    result = process.extractOne(
        vendor_name,
        candidates,
        scorer=fuzz.WRatio,
        score_cutoff=SIMILARITY_THRESHOLD,
    )
    if result is None:
        return None
    best_match, _score, _idx = result
    return best_match
