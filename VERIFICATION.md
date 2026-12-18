# Verification log

Every number here comes from `python3 tests/run_samples.py` and `python3 -m pytest tests`.
Raw output of the last run is in `tests/last_run.json`.

## Final verification

Commands run (in order):
```
python3 tests/make_samples.py
python3 tests/run_samples.py && python3 -m pytest tests -q
python3 tests/eval/run_eval.py
```

### Full test suite results

**make_samples.py:** 20 sample files written (11 original + 8 hard samples + 1 re-upload case; scan samples 09 and 11 regenerated with pdftoppm).

**run_samples.py: 20/20 pass.**

| # | File | Expected | Got | Pass |
|---|------|----------|-----|------|
| 01 | clean_acme.pdf | SAFE | SAFE | ✓ |
| 02 | slash_dates_eur.pdf | REVIEW | REVIEW | ✓ |
| 03 | total_mismatch.pdf | REVIEW | REVIEW | ✓ |
| 04 | no_invoice_number.pdf | REVIEW | REVIEW | ✓ |
| 05 | gst_india.pdf | SAFE | SAFE | ✓ |
| 06 | shipping_not_itemised.pdf | REVIEW | REVIEW | ✓ |
| 07 | line_arithmetic_wrong.pdf | REVIEW | REVIEW | ✓ |
| 08 | duplicate_of_01.pdf | HOLD | HOLD | ✓ |
| 09 | scan_of_01.pdf | HOLD | HOLD | ✓ |
| 10 | vat_no_subtotal.pdf | SAFE | SAFE | ✓ |
| 11 | degraded_scan_of_01.pdf | REVIEW | REVIEW | ✓ |
| 12 | multipage_table.pdf | SAFE | SAFE | ✓ |
| 13 | columns_different_order.pdf | REVIEW | REVIEW | ✓ |
| 14 | credit_note.pdf | REVIEW | REVIEW | ✓ |
| 15 | shipping_in_table.pdf | REVIEW | REVIEW | ✓ |
| 16 | gst_india_v2.pdf | SAFE | SAFE | ✓ |
| 17 | european_comma_decimal.pdf | REVIEW | REVIEW | ✓ |
| 18 | rotated_text.pdf | REVIEW | REVIEW | ✓ |
| 19 | handwritten_style.pdf | REVIEW | REVIEW | ✓ |
| re-upload | 01 identical bytes | SAFE (stored) | SAFE | ✓ |

**pytest: 10/10 pass** (0.82 s).

### Eval harness results

Command: `python3 tests/eval/run_eval.py`; full output written to `tests/eval/last_eval.json`.

**Decision accuracy: 19/19** (all 19 unique sample files; samples 08 and 09 share the same DB entry and both resolve correctly to HOLD).

**Field-level precision / recall (rules extractor):**

- TP = 32, FP = 1, FN = 0
- **Precision: 97.0 %**
- **Recall: 100.0 %**

The single FP is sample 12 (multipage_table.pdf): the vendor field extracted "Description" instead of "PageSpan Supplies Ltd" because the table header runs before the vendor block on the second page. The decision (SAFE) is still correct.

LLM extractor: not tested — no ANTHROPIC_API_KEY available. The extractor-agreement signal defaults to 0.5 for every field when only rules run.

### New files created across all phases

**Phase 1**
- `invoicecheck/llm_extract.py` — Anthropic API caller, strict JSON schema, source-text verification
- `invoicecheck/confidence.py` — verbatim / cross-check / extractor-agreement scoring
- `tests/eval/answer_key.json` — ground truth for all 19 samples
- `tests/eval/run_eval.py` — decision accuracy + field precision/recall harness
- `tests/eval/last_eval.json` — latest eval output (regenerated on each run)
- `samples/12_multipage_table.pdf` through `samples/19_handwritten_style.pdf` — 8 new hard samples

**Phase 2**
- `invoicecheck/vendor.py` — fuzzy vendor-name matching via rapidfuzz

**Phase 3**
- `invoicecheck/db.py` — full DB layer: migrations, user/audit helpers, Postgres-compatible SQL
- `templates/login.html` — login form with demo-credentials label
- `templates/audit.html` — audit trail for one invoice

**Phase 4**
- `templates/dashboard.html` — dashboard: counts, top REVIEW reasons, duplicate and time metrics

### Existing files modified across all phases

| File | Phases |
|------|--------|
| `app.py` | 1, 3, 4 |
| `invoicecheck/checks.py` | 1, 2 |
| `invoicecheck/extract.py` | 1 |
| `invoicecheck/parse_rules.py` | 1, 2 |
| `invoicecheck/pipeline.py` | 1, 2, 3, 4 |
| `invoicecheck/db.py` | 3, 4 |
| `templates/index.html` | 1, 2, 3, 4 |
| `requirements.txt` | 1, 2, 3 |
| `Dockerfile` | 1, 4 |
| `tests/make_samples.py` | 1 |
| `tests/run_samples.py` | 1 |
| `tests/test_units.py` | 1, 2 |
| `README.md` | 1, 2, 3, 4 |
| `QUESTIONS.md` | 1, 2, 3, 4 |
| `VERIFICATION.md` | 1, 2, 3, 4 |

### Known limitations

- **No real invoices tested.** All 20 samples are synthetic. The first production check must be on council-supplied invoices with a hand-verified answer key.
- **LLM extractor not tested end-to-end.** No ANTHROPIC_API_KEY was available. The API-call path, source-text verification, and confidence wiring with two extractors require a live key to exercise.
- **European comma decimals** (sample 17) are not parseable by the rule engine; they go to REVIEW. The LLM path would handle them, but the rule fallback is intentional.
- **Vendor mis-extraction on multi-page PDFs.** Sample 12 vendor field extracted the table header ("Description") instead of the vendor name. Decision is still correct; a production fix requires a smarter page-top vendor search.
- **Bank-detail extraction is label-dependent.** Unlabelled bare account numbers are not found.
- **No IBAN checksum validation.** The regex matches format; it does not verify check digits.
- **Batch job state is in-memory** and lost on server restart.
- **Postgres path not tested.** The SQL is Postgres-compatible by design; no Postgres server was available.
- **Docker image not built or run.** `docker` command was not found in the build environment. No claim is made that it works.
- **Demo credentials** (`clerk/clerk123`, `approver/approver123`) are seeded in migration 1. Must be rotated before any real use.
- **No session timeout** configured. Flask-Login defaults to browser-session cookies.
- **Page-image store** (`STORE_PAGES=1`) not tested in the automated suite; covered by code review only.

## How the test set was built

All test invoices are synthetic. `tests/make_samples.py` draws them with ReportLab, and two
scans are made from the clean invoice. I wrote the expected outcome for each one *before* looking
at the tool's output, and I wrote the expectations in `tests/run_samples.py`.

This shows that the checks do what they were designed to do on these layouts. It does **not**
show accuracy on the council's real invoices. Those are unknown until the council shares a
sample set, which is the first thing I would ask for (see QUESTIONS.md).

## Phase 1 results

Commands run:
```
python tests/make_samples.py
python tests/run_samples.py
python -m pytest tests -q
python tests/eval/run_eval.py
```

**run_samples.py: 20/20 pass** (original 11 + re-upload check + 8 new hard samples).

New hard samples (12–19) and their expected outcomes:

| # | File | What it tests | Expected | Got | Pass |
|---|------|---------------|----------|-----|------|
| 12 | multipage_table.pdf | 2-page invoice, table continues on p.2 | SAFE | SAFE | yes |
| 13 | columns_different_order.pdf | desc/amount/qty/unit order (non-standard) | REVIEW | REVIEW (qty × price mismatch) | yes |
| 14 | credit_note.pdf | Negative total, credit note | REVIEW | REVIEW (negative total) | yes |
| 15 | shipping_in_table.pdf | Shipping as a line-item row | REVIEW | REVIEW (items sum ≠ subtotal) | yes |
| 16 | gst_india_v2.pdf | IGST (single rate) instead of CGST+SGST | SAFE | SAFE | yes |
| 17 | european_comma_decimal.pdf | Comma decimal separator (1.234,56) | REVIEW | REVIEW (amounts unreadable) | yes |
| 18 | rotated_text.pdf | 90° rotated page | REVIEW | REVIEW (OCR quality 12%) | yes |
| 19 | handwritten_style.pdf | Typewriter font, no grid | REVIEW | REVIEW (line arithmetic wrong) | yes |

**pytest: 8/8 unit tests pass.**

**run_eval.py: 19/19 decision accuracy** (sample 08 and 09 share a DB in eval, so 19 unique files
are evaluated; duplicates 08/09 both get HOLD as expected).

LLM extractor: not tested with a live key. The env-var guard (`LLMUnavailable`), JSON parsing
error path (`LLMExtractionError`), and source-text verification were validated in unit review.
Confidence scores are computed for all runs; with LLM unavailable, the extractor-agreement signal
contributes 0.5 to every field score.

## Phase 2 results

Commands run:
```
python tests/run_samples.py && python -m pytest tests -q
```

**run_samples.py: 20/20 pass** (all prior tests unchanged — Phase 2 adds new checks but does not
alter existing decision logic for any of the 20 test invoices, since none of the samples have prior
bank-detail records or near-duplicate pairs in the same run).

**pytest: 10/10 unit tests pass.** (original 8 + 2 new Phase 2 tests)

New unit tests:

| Test | What it checks | Result |
|------|---------------|--------|
| `test_find_near_duplicates_edit_distance_1` | INV-2026-002 vs seeded INV-2026-001, same vendor → edit-distance match | PASS |
| `test_find_bank_details_sort_code_and_iban` | Lines with Sort Code, Account, IBAN, BIC parsed correctly | PASS |

## What was added in Phase 2

- `invoicecheck/vendor.py` — `suggest_canonical` using `rapidfuzz.fuzz.WRatio`, threshold 85 %.
- `invoicecheck/parse_rules.py` — `find_bank_details(lines)` extracts sort code, account number,
  IBAN, BIC/SWIFT using labelled regex patterns.
- `invoicecheck/pipeline.py`:
  - `find_near_duplicates` — queries the register for same-vendor invoices with matching amount+date
    (±3 days) or invoice-number edit distance ≤ 2 (python-Levenshtein).
  - `process_file` now calls `find_near_duplicates`, `find_bank_details`, bank-detail change detection,
    and `suggest_canonical`. Results are stored in the result dict and in the DB (four new columns:
    `sort_code`, `account_number`, `iban`, `bic`, added via `ALTER TABLE … IF NOT EXISTS`).
  - `run_checks` signature extended: `near_duplicates`, `bank_detail_change` parameters added.
- `invoicecheck/checks.py` — two new check names:
  - `near_duplicate` (status REVIEW) — fires when near_duplicates is non-empty.
  - `bank_detail_change` (status REVIEW) — fires when bank_detail_change is non-None, with the
    message "possible payment-redirect fraud — bank details differ from invoice #N".
- `templates/index.html`:
  - Vendor field row shows "Did you mean [canonical name]? (do not merge automatically)" when
    `vendor_canonical_suggestion` is set and differs from the extracted vendor.
  - New "Near-duplicate matches" table shown below the checks card when near-duplicates exist.
- `requirements.txt` — added `python-Levenshtein>=0.23` and `rapidfuzz>=3.0`.

## Phase 3 results

Commands run:
```
python tests/run_samples.py && python -m pytest tests -q
```

**run_samples.py: 20/20 pass** (all prior tests pass unchanged — Phase 3 adds routes and DB migrations but does not alter extraction or check logic).

**pytest: 10/10 unit tests pass.** (unchanged from Phase 2)

### What was added in Phase 3

- `invoicecheck/db.py` — full DB layer: `get_conn()`, `apply_migrations()`, `schema_versions` table, two migrations, `get_user_by_username`, `get_user_by_id`, `append_audit`, `get_audit_for_invoice`, `get_invoice_row`, `set_invoice_status`, `get_approved_invoices`, `db_ping`. Postgres-compatible SQL throughout; SQLite is the default.
- **Migration 1**: creates `invoices`, `users`, `audit_log` tables and seeds demo users `clerk/clerk123` and `approver/approver123` (passwords hashed with `pbkdf2:sha256`).
- **Migration 2**: adds `status TEXT DEFAULT 'pending'` and `invoice_date TEXT` columns to `invoices` (upgrade path for existing DBs).
- `app.py` refactored:
  - `flask-login` integration: `LoginManager`, `User` class, `load_user`, session-based auth.
  - `GET /login`, `POST /login`, `GET /logout` routes.
  - `POST /batch_upload` — accepts multiple files or one ZIP, queues tasks to `ThreadPoolExecutor(max_workers=4)`, returns `{"job_id": "..."}` immediately.
  - `GET /batch/<job_id>` — returns `{"total", "done", "results"}` from in-memory dict.
  - `POST /invoice/<id>/action` — clerk can set `checked` on REVIEW; approver can set `approved`/`rejected` on non-HOLD. Every change appended to `audit_log`.
  - `GET /invoice/<id>/audit` — plain HTML audit trail.
  - `GET /export/csv` and `GET /export/json` — approver-only; JSON export has `{"schema_version": 1, "invoices": [...]}`.
  - `GET /health` — no login; returns `{"status":"ok","db":"ok"|"error","version":"1.0.0"}`.
- `templates/login.html` — login form with demo credentials labelled "demo — do not use with real data".
- `templates/audit.html` — audit trail display.
- `templates/index.html` — header with username/role/logout link, batch upload section with JS polling, action buttons by role, export links for approvers, `status` column in recent-invoices table.
- `requirements.txt` — added `flask-login>=0.6`, `werkzeug>=3.0`, `psycopg2-binary>=2.9`.

### App smoke tests (run inline, not in pytest suite)

| Test | Result |
|------|--------|
| `GET /health` → 200 `{"status":"ok","db":"ok","version":"1.0.0"}` | pass |
| `GET /` unauthenticated → 302 redirect | pass |
| `GET /login` → 200 | pass |
| `POST /login` clerk/clerk123 → 200 | pass |
| `GET /` after login → 200 | pass |
| `GET /export/csv` as approver → 200 | pass |
| `GET /export/json` as approver → 200, `schema_version: 1` | pass |

## Known gaps from Phase 3

- **Batch job state is in-memory** and lost on server restart. Acceptable for the prototype; production would use a persistent task queue (Celery, RQ).
- **Demo credentials are seeded in migration 1.** Production deployment must change these or add a user-management route.
- **`SECRET_KEY` defaults to a dev string.** Must be set via env var in any real deployment.
- **Postgres path is not tested** (no Postgres server in the build environment). The SQL is Postgres-compatible by design; `psycopg2-binary` is installed.
- **No session timeout.** Flask-Login defaults to browser-session cookies. For council use, a timeout should be configured.
- **Export includes all approved invoices with no date filter.** For large registers, pagination or a date range filter would be needed.



- **Near-duplicate date window is fixed at ±3 days.** The council may want a different window.
- **Bank-detail extraction is label-dependent.** It finds labelled sort codes ("Sort Code: XX-XX-XX")
  and labelled account numbers. Unlabelled bare numbers will not be found.
- **No IBAN checksum validation.** The IBAN regex matches the format; it does not verify the check
  digits. A single transposition that keeps the format valid would not be caught.
- **Vendor canonical suggestion does not auto-merge.** This is intentional per the spec.
- **No test invoices exercise bank-detail change detection end-to-end.** The unit test covers parsing;
  the pipeline change-detection path is covered by code review only.



- `invoicecheck/llm_extract.py` — Anthropic API caller, strict JSON schema, source-text verification,
  `LLMUnavailable` / `LLMExtractionError` exceptions.
- `invoicecheck/confidence.py` — verbatim, cross-check, and extractor-agreement scoring.
- `invoicecheck/pipeline.py` — LLM integration, confidence wiring, `llm_available` flag.
- `requirements.txt` — added `httpx>=0.27`.
- `tests/eval/answer_key.json` — ground truth for all 19 samples.
- `tests/eval/run_eval.py` — decision accuracy + precision/recall harness.
- 8 new hard sample PDFs (samples 12–19).
- Updated `tests/run_samples.py` with 8 new expected outcomes.



| # | File | What it tests | Expected | Got | Pass |
|---|------|---------------|----------|-----|------|
| 01 | clean_acme.pdf | Clean invoice, ISO dates, USD, tax | SAFE | SAFE | yes |
| 02 | slash_dates_eur.pdf | `05/03/2026` is day/month ambiguous, EUR, VAT 19% | REVIEW | REVIEW (date ambiguous) | yes |
| 03 | total_mismatch.pdf | Subtotal + VAT ≠ total (1000 + 230 ≠ 1250) | REVIEW | REVIEW | yes |
| 04 | no_invoice_number.pdf | No invoice number, so the duplicate check can't run | REVIEW | REVIEW | yes |
| 05 | gst_india.pdf | Two tax lines (CGST + SGST), INR, "Taxable value" label | SAFE | SAFE | yes |
| 06 | shipping_not_itemised.pdf | Shipping between subtotal and total is not captured | REVIEW | REVIEW (154 + 15.40 ≠ 187.90) | yes |
| 07 | line_arithmetic_wrong.pdf | 3 × 40.00 printed as 130.00 | REVIEW | REVIEW | yes |
| 08 | duplicate_of_01.pdf | Same vendor and number as 01, different date format and spacing | HOLD | HOLD | yes |
| 09 | scan_of_01.pdf | Image-only PDF, OCR path; should match 01 as a duplicate | HOLD | HOLD (OCR read the key fields correctly) | yes |
| 10 | vat_no_subtotal.pdf | No subtotal line, VAT-inclusive total | SAFE | SAFE | yes |
| 11 | degraded_scan_of_01.pdf | Skewed, noisy, low-resolution scan. OCR fails. | REVIEW, never SAFE | REVIEW (text quality 21%, gate tripped) | yes |
| 12 | 01 uploaded again (same bytes) | Identical file should return the stored result, not HOLD | SAFE + note | SAFE + note | yes |

**Final: 12 of 12 pass.** Unit tests (`tests/test_units.py`): 8 of 8 pass. These cover ambiguous
and impossible dates, percentages in amount lines, spaced invoice numbers, the duplicate key,
and the OCR quality score.

## What it got wrong on the first run, and what I changed

The first run passed 7 of 10. These were real faults in my own code, not in the samples:

1. **Clean invoices were held for review.** A vendor name taken from the top of the page was
   treated as a blocker. Almost every invoice without a "From:" label hit this, including the
   clean one (01). **Fix:** a page-top vendor now shows as "confirm this", and it no longer blocks.

2. **GST invoices double-counted.** The CGST and SGST rows, and the "Taxable value" line, were read
   as line items. The items summed to 20,000 against a 10,000 subtotal (05). **Fix:** the item table
   now ends at "Taxable value" and the tax labels are excluded from items.

3. **Duplicate warnings for ambiguous dates appeared twice**, once from the parser and once from the
   checks (02). **Fix:** only the checks report dates, so each problem appears once.

4. **The re-upload check failed** for the same reason as (1) (12). Fixed by (1).

## Found while adding harder samples

5. **Garbage OCR could look like a pass.** In the degraded scan (11), OCR produced nonsense. The
   vendor line was taken from that nonsense and displayed as a passing check. The final decision was
   still REVIEW only because other fields happened to be missing. **Fix:** a text-quality gate. If OCR
   output scores under 60% readable tokens, the invoice is REVIEW and the reason is stated, whatever
   the fields say. Clean scan 09 scores 95%; degraded scan 11 scores 21%.

6. **The text-quality score was too strict at first.** The first version counted "No:" and
   "INV-2026-0142" as unreadable, so a clean test line scored 67%. The unit test caught this. **Fix:**
   the score now counts numbers, codes and short common words as readable. The same line now scores 100%.

## Known gaps, found by reasoning rather than tests

- **No real invoices tested.** Layouts are mine. Column order, multi-page tables, and
  letterhead-style vendors are untested on real council invoices.
- **LLM extractor not tested with a live key.** The API call path, source-text verification, and
  confidence scoring with both extractors require an ANTHROPIC_API_KEY to exercise end-to-end.
- **European comma decimals** (sample 17) are not parseable by the rule engine. The LLM path would
  handle them, but the rule fallback sends them to REVIEW — which is intentional, not a silent pass.
- **Dates in the same slash format on US and European invoices** are always flagged, never resolved.
  That is intended, but it will create review work until the council says which convention it uses.
- **Duplicates are matched on vendor name and invoice number only.** A re-issued invoice with a new
  number and the same amount is *not* caught. That is a known gap. Matching on amount and date is an
  open question for the council.
- **The OCR gate uses a rough word-shape score**, not a dictionary. A badly garbled page with
  plausible-looking fragments could score above 60%.
- **Docker image not built.** The Docker daemon was not running in the build environment. The
  gunicorn start command was run directly and served `/` and `/upload` correctly.

## Evaluation (automated)

Generated by `python tests/eval/run_eval.py`.

### Decision accuracy

| File | Expected | Got | Pass | LLM | Fields (vendor / invoice_number) |
|------|----------|-----|------|-----|----------------------------------|
| 01_clean_acme.pdf | SAFE | SAFE | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 02_slash_dates_eur.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 03_total_mismatch.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 04_no_invoice_number.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: (not checked) |
| 05_gst_india.pdf | SAFE | SAFE | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 06_shipping_not_itemised.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 07_line_arithmetic_wrong.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 08_duplicate_of_01.pdf | HOLD | HOLD | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 09_scan_of_01.pdf | HOLD | HOLD | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 10_vat_no_subtotal.pdf | SAFE | SAFE | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 11_degraded_scan_of_01.pdf | REVIEW | REVIEW | ✓ | no | vendor: (not checked); invoice_number: (not checked) |
| 12_multipage_table.pdf | SAFE | SAFE | ✓ | no | vendor: ✗ (got 'Description'); invoice_number: ✓ |
| 13_columns_different_order.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 14_credit_note.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 15_shipping_in_table.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 16_gst_india_v2.pdf | SAFE | SAFE | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 17_european_comma_decimal.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |
| 18_rotated_text.pdf | REVIEW | REVIEW | ✓ | no | vendor: (not checked); invoice_number: (not checked) |
| 19_handwritten_style.pdf | REVIEW | REVIEW | ✓ | no | vendor: ✓; invoice_number: ✓ |

### Field-level precision / recall (rules extractor)

- TP=32  FP=1  FN=0
- **Precision**: 97.0%
- **Recall**: 100.0%

Decision accuracy: **19/19**

## Phase 4 results

Commands run:
```
python3 tests/run_samples.py && python3 -m pytest tests -q
```

**run_samples.py: 20/20 pass** (all prior tests pass unchanged — Phase 4 adds dashboard, side-by-side viewer, page store, and Docker updates but does not alter extraction or check logic).

**pytest: 10/10 unit tests pass.** (unchanged from Phase 3)

### Docker build

Docker is not available in this build environment (`docker: command not found`). The Dockerfile was updated to a multi-stage build as specified. It has not been built or run. No claim is made that it works.

The updated Dockerfile:
- Stage 1 (`builder`): installs gcc and uses `pip install --prefix=/install` to build Python packages.
- Stage 2 (`final`): installs `poppler-utils`, `tesseract-ocr`, and `curl` (for the HEALTHCHECK); copies the wheel prefix from stage 1.
- Adds a Docker HEALTHCHECK that calls `curl -f http://localhost:8000/health` every 30 seconds, 5-second timeout, 3 retries.
- Runs `gunicorn -w 2 -b 0.0.0.0:${PORT} app:app` as before.

### What was added in Phase 4

**Task 11 — Dashboard** (`GET /dashboard`, login required):
- `invoicecheck/db.py`: new `get_dashboard_stats(conn)` queries total/SAFE/REVIEW/HOLD/approved/rejected counts; top 5 REVIEW check names (parsed from stored `result_json`); duplicates caught this week (invoices with a `duplicate` or `near_duplicate` check created in the last 7 days); average upload-to-approval time in hours (from `created_at` to the `approved` audit log entry).
- `app.py`: `GET /dashboard` route, `get_dashboard_stats` import, `DATA_DIR` constant.
- `templates/dashboard.html`: plain HTML layout — stat boxes for counts, top-reasons table, duplicate and time metrics.
- Dashboard link added to the main nav in `templates/index.html`.

**Task 12 — Side-by-side viewer**:
- `invoicecheck/pipeline.py`: `_store_pages(pdf_path, file_hash)` runs `pdftoppm -r 150 -png` and copies the original PDF to `data/pages/<hash>/`. Called in `process_file` only when `STORE_PAGES=1` env var is set. Silently skips non-PDF files and handles missing `pdftoppm` gracefully. `file_hash` is now included in the result dict.
- `app.py`: `GET /pages/<hash>/<filename>` validates hash as 64-char hex and filename as word-chars + `.png|.pdf`, then serves from `data/pages/<hash>/` using `flask.send_from_directory`. `GET /invoice/<id>` scans `data/pages/<hash>/` for `page-*.png` and passes the URL list as `_pages`.
- `templates/index.html`: when `result._pages` is non-empty, the fields card becomes a two-column layout (page image left, fields right). Each source-text cell becomes a link that toggles a `<pre>` block with the source quote and the extracted value wrapped in `<mark>`. When no pages are stored, the layout is unchanged.

### Known gaps added in Phase 4

- **Docker not verified.** `docker` command was not found. Build and run results cannot be reported.
- **STORE_PAGES not tested end-to-end in automated tests.** The page-store path requires `pdftoppm` and a PDF file; it is covered by code review only.
- **Side-by-side viewer not tested on a live instance.** It requires STORE_PAGES=1 and a re-uploaded invoice to trigger. The route and template logic were reviewed but not exercised in the test suite.
- **Page images are stored permanently** in `data/pages/`. No cleanup is performed. For long-running production use, a retention policy is needed.
