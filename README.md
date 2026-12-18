# Invoice check: <your name>

## The problem, in my words

The council's accounts team receives hundreds of supplier invoices a week as PDFs and scans. Clerks
retype them into the payment system. Mistakes get through, and last month one invoice was paid twice.

So the job is not "read invoices with AI". The real job is to stop two things: a wrong amount or
vendor going into payment, and the same invoice going into payment twice. A clerk should be able to
see, for each invoice, whether it can be approved as is or needs a person to look.

## Questions I asked (and the answers), and questions I'd still ask

I could not ask the council these before starting, so the questions are in `QUESTIONS.md`, with the
assumption I made for each. The most important are: whether the council may send real invoices to
a cloud service at all, which date order it uses, and whether a duplicate means the same number, the
same amount, or both.

## Assumptions I made

Full list in `QUESTIONS.md`. The main ones:

- Invoices are in English, in one currency each, with a total the clerk can check.
- Slash dates like `05/03/2026` are **ambiguous**. I do not guess. The invoice is sent to review.
  The default order for the rare cases I do resolve is day/month (`DMY`, in `invoicecheck/parse_rules.py`).
- A duplicate means the same vendor and invoice number, ignoring case, spaces and punctuation.
- "Safe to approve" means the automated checks passed. A clerk still confirms the fields against the document.
- Nothing is paid or approved by this tool. It only sorts invoices.

## Phase 4 additions (polish)

**Dashboard.** `GET /dashboard` (login required) shows counts by decision (total, SAFE, REVIEW, HOLD, approved, rejected), the top 5 REVIEW check reasons drawn from stored results, how many duplicate-flagged invoices were processed in the last 7 days, and the average time from upload to approval for approved invoices.

**Side-by-side viewer.** When `STORE_PAGES=1` is set and a PDF is uploaded, the invoice view at `GET /invoice/<id>` renders a two-column layout: the original page image on the left, the extracted fields on the right. Each field's source text is a link; clicking it shows a `<pre>` block with the source quote and the extracted value highlighted with `<mark>`. When pages are not stored the fields panel appears alone.

To enable page storage:
```
STORE_PAGES=1
```
This runs `pdftoppm -r 150 -png` after text extraction and copies the original PDF to `data/pages/<hash>/`. It is off by default. It requires `poppler-utils` to be installed.

Page images are served by `GET /pages/<hash>/<filename>`. Path traversal is blocked: the hash must be 64-char hex and the filename must match `[\w-]+\.(png|pdf)`.

**Docker.** The Dockerfile was updated to a multi-stage build:
- Stage 1 (`builder`): builds Python packages with gcc.
- Stage 2 (`final`): installs `poppler-utils`, `tesseract-ocr`, and `curl`, copies built wheels from stage 1.
- Adds a HEALTHCHECK (`curl -f http://localhost:8000/health`) that runs every 30 seconds.
- **Docker was not available in the build environment.** No claim is made that the image builds or runs. See VERIFICATION.md.

**New routes (Phase 4)**

| Route | Auth | Description |
|-------|------|-------------|
| `GET /dashboard` | any | Counts, top REVIEW reasons, duplicates this week, avg time to approval |
| `GET /pages/<hash>/<filename>` | any | Serve stored page PNG or original PDF (STORE_PAGES=1 only) |



**Login and roles.** Every page requires a login. Two demo accounts are seeded automatically:

| Role | Username | Password | What they can do |
|------|----------|----------|-----------------|
| Clerk | `clerk` | `clerk123` | Mark REVIEW invoices as `checked` |
| Approver | `approver` | `approver123` | Approve or reject non-HOLD invoices; download exports |

⚠ These are **demo credentials**. Do not use with real invoice data.

**Audit log.** Every status change is recorded with who, what, when, and before/after values. View it at `GET /invoice/<id>/audit`.

**Batch upload.** The home page has a batch upload form that accepts multiple files or a single ZIP. Files are processed in background threads (up to 4 at once). A progress bar polls `GET /batch/<job_id>` every 2 seconds and renders results inline when done. No external task queue.

**Exports.** Approvers see download links for all approved invoices as CSV (`GET /export/csv`) and JSON (`GET /export/json`). The JSON export includes `{"schema_version": 1, "invoices": [...]}`.

**Health endpoint.** `GET /health` returns `{"status": "ok", "db": "ok"|"error", "version": "1.0.0"}`. No login required. Suitable for uptime monitoring.

**Database migrations.** All DB code is in `invoicecheck/db.py`. A `schema_versions` table tracks which migrations have run. On startup, any pending migrations are applied in order. Supports SQLite (default) and Postgres (set `DATABASE_URL=postgres://...`). To use Postgres, set `DATABASE_URL` and ensure `psycopg2-binary` is installed.

## What I built and how to run it

**What it does.** A clerk uploads a PDF, PNG, JPG, TIFF or TXT invoice. The app shows:

- the extracted fields (vendor, invoice number, dates, currency, subtotal, tax, total),
  with the line of text each value came from,
- the line items, with quantity × price checked against each amount,
- a list of checks, each marked SAFE, REVIEW or HOLD,
- one decision at the top:
  - **HOLD**: a likely duplicate of an invoice already processed. Do not pay.
  - **REVIEW**: something is missing, inconsistent or ambiguous. A person must look.
  - **SAFE**: every automated check passed. The clerk still confirms the fields.

Phase 2 adds three fraud-detection features that run on every invoice:

- **Near-duplicate detection**: if the same vendor has a prior invoice with the same amount and
  date (within ±3 days), or a similar invoice number (Levenshtein edit distance ≤ 2), the invoice
  is flagged REVIEW with the matching invoice linked. Only an exact vendor + number match is HOLD.
- **Bank-detail change detection**: sort code, account number, IBAN and BIC/SWIFT are extracted
  from the invoice text. If any populated field differs from the most recent invoice for the same
  vendor, a REVIEW check is added with the message "possible payment-redirect fraud".
- **Vendor canonical suggestion**: fuzzy matching (WRatio ≥ 85 %) against all known vendor names
  in the register. If a close match is found, a note appears near the vendor field:
  "Did you mean [canonical name]? (do not merge automatically)".

A register of every processed invoice is kept in SQLite, which is what makes the duplicate check work.

**How it reads invoices.**

1. If the PDF has a text layer, `pdftotext -layout` extracts it. Layout is kept so table columns stay aligned.
2. If there is no text layer, the page is rendered at 300 dpi and read with Tesseract OCR. The clerk sees that it was OCR.
3. A rule-based parser pulls the fields. It is conservative: when a value is ambiguous it records a
   warning instead of choosing one.
4. An optional LLM extractor can run alongside the rule parser (see **LLM extractor** below).
5. The checks decide the outcome. They do not trust the parser's confidence. They check arithmetic
   and presence, and they check the register.

**LLM extractor.** Set both env vars to activate it:

```
ANTHROPIC_API_KEY=<your key>
ALLOW_CLOUD_EXTRACTION=1
```

When both are set, the app also calls `claude-haiku-5-5` via the Anthropic Messages API and asks it
to return strict JSON with every value paired with its exact source text from the document. The
source text is verified to appear verbatim in the document before the value is used. If either
env var is absent the app runs rules only and says so. **Data is never sent to Anthropic unless
both variables are set.** The extraction method (rules / llm+rules) is shown in every result.

**Per-field confidence scores.** Each extracted field now has a `confidence` score (0.0–1.0),
computed from three signals averaged together:

| Signal | 1.0 | lower |
|--------|-----|-------|
| verbatim | value appears as-is in the document text | 0.5 if not found |
| cross-check | the field's arithmetic check passed | 0.4 if check failed |
| extractor agreement | both extractors returned the same value | 0.5 if only one ran |

Confidence is shown next to each field. It never changes a REVIEW decision to SAFE — the
decision is based solely on the deterministic checks.

The checks are the part I'd trust most, and they are deliberately simple. Each one prints the numbers
it used, so a clerk can see why an invoice was flagged.

**Run it locally**

```bash
# system tools: poppler (pdftotext, pdftoppm) and tesseract
#   Debian/Ubuntu: sudo apt install poppler-utils tesseract-ocr
#   macOS:         brew install poppler tesseract
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python app.py                      # http://127.0.0.1:8000
# Log in: clerk/clerk123 or approver/approver123 (demo credentials — see above)
```

**Run the tests**

```bash
pip install -r requirements-dev.txt
python tests/make_samples.py       # regenerates samples/ (PDFs, plus scans of invoice 01)
python tests/run_samples.py        # runs every sample through the pipeline and checks the outcome
python -m pytest tests -q          # unit tests
```

**Deploy.** A `Dockerfile` and a `render.yaml` blueprint are included. Render's free web-service
tier builds and runs it with poppler and tesseract installed, and `/health` for uptime checks.
**Free hosting is fine for a demo with synthetic invoices. It is not appropriate for real council
invoices**, which contain personal and financial data. On the free tier there is no persistent disk,
so the SQLite register is lost on every redeploy. See QUESTIONS.md.

**Layout**

```
app.py                      Flask routes (upload, result, login, batch, exports, health)
invoicecheck/db.py          DB layer: migrations, user/audit helpers, Postgres/SQLite support
invoicecheck/extract.py     file -> text (text layer, OCR fallback)
invoicecheck/parse_rules.py text -> candidate fields, line items, bank details
invoicecheck/llm_extract.py LLM extractor (Anthropic API, optional, requires env vars)
invoicecheck/confidence.py  per-field confidence scoring (verbatim, cross-check, agreement)
invoicecheck/checks.py      candidate fields -> SAFE / REVIEW / HOLD with reasons
invoicecheck/pipeline.py    glue, duplicate register (SQLite), near-duplicate & bank-detail checks
invoicecheck/vendor.py      fuzzy vendor name matching (rapidfuzz)
templates/index.html        the main page (upload, results, batch upload, action buttons)
templates/login.html        login page with demo credentials label
templates/audit.html        audit trail for one invoice
tests/                      sample generator, sample runner, unit tests
tests/eval/                 evaluation harness: answer_key.json, run_eval.py, last_eval.json
samples/                    generated test invoices (PDFs)
VERIFICATION.md             what was tested, what came out, what was wrong and fixed
QUESTIONS.md                questions for the council, and my assumptions
```

**How it checks it works.**

See `VERIFICATION.md` for the full log. In short:

- **20 test invoices** cover the clean case, ambiguous dates, a total that doesn't add up, a missing
  invoice number, two-rate GST tax, shipping outside the item table, a wrong line calculation, an
  exact duplicate with different formatting, a clean scan, a VAT-inclusive invoice with no subtotal,
  a re-upload of the same file, a degraded scan, a two-page invoice, non-standard column order,
  a credit note, shipping as a line item, IGST (single-rate), European comma decimals, a rotated
  scan, and a typewriter-style invoice.
- **20 of 20 pass.** Unit tests: 8 of 8 pass.

**What this does not prove.** All test invoices are synthetic, and I wrote their layouts. The tool
is untested on real council invoices. That is the first thing to check, and I have asked for samples
in `QUESTIONS.md`.

## How I used AI tools

I built this with an AI coding assistant (Claude). It wrote most of the code, the sample generator,
the tests and drafts of these notes. I decided the scope and the design: rule-based extraction with
deterministic checks, the HOLD / REVIEW / SAFE outcomes, and the decision to leave the AI out of the
decision itself. I ran every test, read the failing output, and made the fixes listed in
`VERIFICATION.md`. I am responsible for every line submitted. *(Edit this section so it is true for you before submitting.)*

I did **not** build an LLM-based extractor initially, but Phase 1 added it. The code path is behind
two env var gates and was tested offline (without a real API key) by verifying the env-var guard
and JSON validation paths. The checks sit on top of it unchanged.

**New routes (Phase 3)**

| Route | Auth | Description |
|-------|------|-------------|
| `GET /login` | — | Login page with demo credentials label |
| `POST /login` | — | Authenticate and set session cookie |
| `GET /logout` | any | Clear session and redirect to login |
| `POST /batch_upload` | any | Upload multiple files or a ZIP; returns `{"job_id": "..."}` |
| `GET /batch/<job_id>` | any | Poll batch job: `{"total": N, "done": M, "results": [...]}` |
| `POST /invoice/<id>/action` | clerk/approver | Set status (`checked`, `approved`, `rejected`) |
| `GET /invoice/<id>/audit` | any | Audit trail for one invoice |
| `GET /export/csv` | approver | Download approved invoices as CSV |
| `GET /export/json` | approver | Download approved invoices as JSON (schema v1) |
| `GET /health` | — | Health check: `{"status":"ok","db":"ok"\|"error","version":"1.0.0"}` |

## What I'd do next with more time

1. **Get real invoices** (anonymised, 30–50 of them) from the council, and measure field accuracy
   against a hand-checked answer key. Without this, every accuracy claim is a guess.
2. **Test the LLM extractor** with a real API key against the answer key and add its precision/recall
   to VERIFICATION.md.
3. **Persist safely**: a real database, authentication, an audit trail of who approved what, and a
   decision on where data is hosted.
4. **Export** approved invoices in the payment system's format.
5. **Batch upload** and background processing.
6. **Dashboard** with duplicate counts, REVIEW reasons, and time-to-decision metrics.
7. **Side-by-side viewer**: rendered PDF page on the left, extracted fields on the right, each linked to its evidence.

## Demo: <link to a 3–5 minute video>

*Not yet recorded. Deployment link: not yet available.*
