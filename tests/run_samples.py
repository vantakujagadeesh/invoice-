"""Run every sample through the real pipeline and compare with the expected decision.

Usage: python tests/run_samples.py
Uses a throwaway data directory so runs do not contaminate each other.
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["INVOICECHECK_DATA"] = tempfile.mkdtemp(prefix="ic-test-")

from invoicecheck import pipeline  # noqa: E402

# Expected decision per sample, and the reason we expect it to be given.
EXPECTED = [
    ("01_clean_acme.pdf", "SAFE", "clean invoice, all arithmetic consistent"),
    ("02_slash_dates_eur.pdf", "REVIEW", "05/03/2026 is ambiguous day/month"),
    ("03_total_mismatch.pdf", "REVIEW", "subtotal 1000 + VAT 230 = 1230, total shows 1250"),
    ("04_no_invoice_number.pdf", "REVIEW", "no invoice number, so duplicate check cannot run"),
    ("05_gst_india.pdf", "SAFE", "two tax lines (CGST+SGST) sum to 1800; INR"),
    ("06_shipping_not_itemised.pdf", "REVIEW", "shipping sits between subtotal and total; 154+15.40 != 187.90"),
    ("07_line_arithmetic_wrong.pdf", "REVIEW", "3 x 40.00 shown as 130.00"),
    ("08_duplicate_of_01.pdf", "HOLD", "same vendor and invoice number as 01, different file"),
    ("09_scan_of_01.pdf", "HOLD", "scan of 01 (OCR): should match 01 and hold as duplicate"),
    ("10_vat_no_subtotal.pdf", "SAFE", "no subtotal line; items 500 + VAT 100 = total 600"),
    ("11_degraded_scan_of_01.pdf", "REVIEW", "poor scan: OCR unreadable, must never pass as SAFE"),
    ("12_multipage_table.pdf", "SAFE", "two-page invoice, 12 items at 100.00 each; subtotal+tax=total"),
    ("13_columns_different_order.pdf", "REVIEW", "non-standard column order; rule parser can't read line items"),
    ("14_credit_note.pdf", "REVIEW", "negative total on credit note triggers REVIEW"),
    ("15_shipping_in_table.pdf", "REVIEW", "shipping as line item; subtotal+tax may not match rule-parsed items"),
    ("16_gst_india_v2.pdf", "SAFE", "IGST single-rate invoice; taxable value + IGST = total"),
    ("17_european_comma_decimal.pdf", "REVIEW", "comma decimal separators not parseable by rule engine"),
    ("18_rotated_text.pdf", "REVIEW", "90-degree rotated page; OCR or no text layer means poor reading"),
    ("19_handwritten_style.pdf", "REVIEW", "typewriter font, no grid; line items may not parse correctly"),
]

SAMPLES = os.path.join(ROOT, "samples")


def main():
    failures = 0
    rows = []
    for name, expected, why in EXPECTED:
        path = os.path.join(SAMPLES, name)
        result = pipeline.process_file(path, name)
        got = result.get("decision")
        ok = got == expected
        failures += 0 if ok else 1
        reasons = [c["message"] for c in result.get("checks", []) if c["status"] != "SAFE"]
        rows.append({
            "file": name,
            "expected": expected,
            "got": got,
            "pass": ok,
            "method": result.get("extraction_method"),
            "why_expected": why,
            "non_safe_checks": reasons,
            "fields": {k: (v.get("value") if isinstance(v, dict) else v)
                       for k, v in (result.get("fields") or {}).items()},
        })

    # Re-upload of an identical file must return the stored result, not a duplicate hold.
    again = pipeline.process_file(os.path.join(SAMPLES, "01_clean_acme.pdf"), "01_clean_acme.pdf")
    rows.append({"file": "01 re-uploaded (identical bytes)", "expected": "SAFE (stored result)",
                 "got": again.get("decision"), "pass": again.get("decision") == "SAFE" and bool(again.get("note"))})
    failures += 0 if rows[-1]["pass"] else 1

    for r in rows:
        status = "PASS" if r["pass"] else "FAIL"
        print(f"{status}  {r['file']:<34} expected={r['expected']:<8} got={r['got']}")
        for reason in r.get("non_safe_checks", []):
            print(f"        - {reason}")
    print()
    print(f"{len(rows) - failures}/{len(rows)} passed")
    with open(os.path.join(ROOT, "tests", "last_run.json"), "w") as fh:
        json.dump(rows, fh, indent=2, default=str)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
