# Questions & assumptions

These are the questions I would ask the council before building for real. Each one has the
assumption I used instead, so the build can carry on. The first group decides whether this can be
used at all.

## Must answer before any real data

1. **May invoices go to a cloud AI service and a hosted app at all?** Invoices carry supplier bank
   details, personal names (sole traders) and spending data. Assumed: no real data goes anywhere
   until data-processing terms, hosting location and retention are agreed. The demo uses synthetic
   invoices only.
2. **Where must the data live?** UK, EU or US hosting? On-premises? Assumed: on-premises or an
   in-country host. Free hosting is for the demo only.
3. **Who may sign in, and who approves?** Assumed: a single shared login for the demo. Real use needs
   named accounts, roles (clerk, approver), and an audit trail of who approved what.

## Accuracy and what "safe" means

4. **What error rate is acceptable, and who signs it off?** Assumed: no invoice goes to SAFE unless
   every automated check passes, and the clerk still confirms the fields. Real accuracy is unknown
   until the council shares samples.
5. **What happens to a REVIEW invoice?** Does it go back to the supplier, to a manager, or to a clerk
   who retypes it as today? Assumed: it stays in a queue and the tool does not pay or approve anything.
6. **Is it acceptable that the tool never auto-approves?** Assumed: yes. The tool sorts, and a person decides.

## Duplicates (the paid-twice problem)

7. **What counts as a duplicate?** Same supplier and invoice number? Same amount and date from any
   supplier? Re-sent invoices with a new number? Assumed: same supplier and invoice number only, which
   misses re-issued invoices. I would like a near-match rule, but I need their examples first.
8. **Should duplicates be checked against the payment system's history, not just this tool's
   register?** Assumed: only invoices processed by this tool. The council's payment system may already
   hold older invoices.
9. **Can a rejected invoice be uploaded again legitimately?** Assumed: re-uploading the identical file
   returns the stored result. A corrected version with the same number is held as a duplicate.

## Formats and conventions

10. **Which date order?** `05/03/2026` could be 5 March or 3 May. Assumed: flagged for review every
    time, with day/month used only when no reading is possible. The council should confirm its convention.
11. **Which currencies, and is there any conversion?** Assumed: one currency per invoice, no conversion,
    and mixed currencies go to review.
12. **Which tax rules?** VAT, GST (with CGST/SGST/IGST), or sales tax? Are tax amounts shown per line or
    only in total? Assumed: any tax line is summed and checked against the total.
13. **What invoice types exist?** Credit notes, pro-forma invoices, multi-page invoices, invoices
    with purchase-order numbers? Assumed: credit notes and zero totals go to review. Pro-formas are
    not handled.
14. **What does the payment system need?** Purchase-order number, cost centre, ledger code, VAT code?
    Assumed: none of these are extracted yet, and the output is the fields shown on screen.

## Input and volume

15. **How do invoices arrive?** Email, a supplier portal, paper scans, a shared mailbox? Assumed: a
    manual upload, one at a time.
16. **How many a week, and how many pages each?** Assumed: a few hundred per week, one to three pages.
    At that volume, a manual upload is fine. Batch upload is the next step.
17. **Are scans common, and how good are they?** Assumed: mostly digital PDFs, with some scans.
    Poor scans go to review. OCR quality was tested only on one clean scan and one degraded one.
18. **Which language?** Assumed: English only. Other languages would need a different parser.

## Integration

19. **How do approved invoices reach the payment system?** A file export, an API, or retyping as today?
    Assumed: the tool only shows results on screen. No integration.
20. **Is there an existing supplier master list?** Vendor names differ across invoices ("ACME Ltd",
    "Acme Supplies"). Assumed: keys are normalised, but there is no master list yet.

## Assumptions in the build, in one place

- English invoices, one currency each, with a total the clerk can check against the document.
- Slash dates are flagged as ambiguous and go to review. The day/month default is only a fallback.
- A duplicate is the same vendor and invoice number. Case, spaces and punctuation are ignored, and
  company suffixes such as Ltd and Inc are removed.
- The vendor is the labelled "From" or "Vendor" value if present, otherwise the top line of the page.
  A top-line vendor is shown for confirmation and does not block approval.
- Arithmetic checks use a tolerance of 0.01 in the invoice currency.
- A scan with text quality under 60% is REVIEW whatever the fields say.
- The register is local SQLite, kept on disk. It is not backed up, and it does not survive a
  redeploy on free hosting.
- The tool approves and pays nothing. It only sorts invoices into SAFE, REVIEW and HOLD.

## New open questions from Phase 1

21. **LLM data consent**: Even with ALLOW_CLOUD_EXTRACTION=1, the council should confirm in writing
    which data may be sent to Anthropic, and under what retention terms. Assumed: opt-in flag is
    necessary but not sufficient; legal sign-off is also required.

22. **LLM model selection**: `claude-haiku-5-5` is fast and cheap. For council production use, should
    a more capable model be used at higher cost, or is haiku accuracy sufficient? This requires
    measuring against a real answer key.

23. **Confidence threshold**: What confidence score should trigger an automatic REVIEW flag even when
    all arithmetic checks pass? Currently confidence never overrides checks. Should it? Assumed: no,
    confidence is advisory only.

24. **European comma decimals**: Sample 17 (Eurodruck) uses comma decimal separators and cannot be
    parsed by the rule engine. The LLM extractor would handle this. Should the rule parser also be
    extended? Assumed: LLM path handles it; rule fallback sends it to REVIEW.

25. **Typewriter/handwritten invoices**: Sample 19 triggers REVIEW due to a line arithmetic error,
    but only because one was deliberately introduced. A real handwritten invoice with correct
    arithmetic would pass. Is that acceptable? Assumed: yes, checks are arithmetic-based, not
    format-based.

## New open questions from Phase 4

38. **Page image retention**: STORE_PAGES=1 saves rendered PNGs and original PDFs permanently in `data/pages/`. Should there be a retention policy (e.g. delete after N days or after the invoice is approved)? Assumed: no auto-cleanup for the prototype; ops responsibility in production.

39. **Dashboard date range**: The "duplicates this week" metric uses a fixed 7-day window. Should the dashboard allow filtering by date range? Assumed: fixed window is sufficient for the prototype.

40. **Average time to approval**: The metric only counts invoices that have an `approved` audit log entry. REVIEW and pending invoices are excluded. Is that the right definition of "time to decision"? Assumed: upload-to-approval is the most useful measure, since only approved invoices represent a completed workflow.

41. **Docker healthcheck credentials**: The HEALTHCHECK calls `/health` with no authentication, which is correct since `GET /health` requires no login. If authentication is ever added to `/health`, the HEALTHCHECK command will need updating.

## New open questions from Phase 3

31. **User management**: The prototype seeds two demo accounts. In production, who can add or remove users, and should there be a self-service registration or admin-only user creation? Assumed: admin-only, to be implemented when real roles are confirmed.

32. **Session timeout**: How long should a clerk session stay active before requiring re-login? Assumed: browser-session duration only (no explicit timeout). The council's IT policy likely mandates a timeout.

33. **Batch upload limits**: Is there a maximum number of files per batch, or a maximum total upload size? Currently capped at 50 MB per request. Assumed: 50 files or 50 MB, whichever comes first; adjust when volume is known.

34. **Export format**: Does the payment system accept CSV, JSON, or neither? The current exports are structured for human review. Integration with the payment system would need the specific field names and format it expects.

35. **Audit log retention**: How long must the audit trail be kept? Currently stored in SQLite (lost on redeploy). Production requires a persistent database with a backup strategy.

36. **HOLD invoice workflow**: Can an approver ever override a HOLD decision (e.g. after confirming with the supplier that the invoice is not a duplicate)? Currently HOLD invoices cannot be approved. This may need a supervisor override role.

37. **Secret key management**: The Flask `SECRET_KEY` defaults to a dev string. For production, this must be set via env var and rotated. Assumed: ops responsibility.



26. **Near-duplicate date window**: The current window is ±3 days. Should it be wider (e.g. ±7 days
    for invoices that arrive late) or narrower? Assumed: 3 days is a reasonable start.

27. **Bank-detail change threshold**: Currently any populated field that differs from the previous
    invoice triggers REVIEW. Should some fields be more authoritative than others (e.g. IBAN over
    sort code)? Assumed: first differing populated field triggers the flag.

28. **Vendor canonical threshold**: The 85 % WRatio threshold was chosen to avoid false positives.
    Should it be configurable per council? Assumed: 85 % is a sensible default for English company
    names.

29. **Bank-detail change notification**: Should a clerk be explicitly prompted to contact the vendor
    to verify new bank details before marking the invoice as checked? Currently it is a REVIEW
    reason only. Assumed: a human must handle this.

30. **Vendor master list**: Phase 2 uses the register itself as the canonical vendor list (fuzzy
    match against previously seen names). The council may have an authoritative supplier master list.
    Should canonical names come from that instead? Assumed: register-based is a safe default for the
    prototype.
