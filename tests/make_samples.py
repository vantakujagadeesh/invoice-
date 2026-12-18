"""Generate test invoices with known correct answers.

Run: python tests/make_samples.py  (writes into samples/)
Each sample records the outcome we expect. Some are deliberately messy or wrong.
The expectations live in tests/expectations.json so the checks can be re-run.
"""
import json
import os
import subprocess
import tempfile

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "samples")


def draw_invoice(path, lines, font_size=10):
    """lines: list of strings, or lists of (x_offset_pts, text) cells for column layouts."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60
    for line in lines:
        if isinstance(line, tuple) and line and line[0] == "gap":
            y -= line[1]
            continue
        if isinstance(line, list):
            for x, text in line:
                c.setFont("Helvetica", font_size)
                c.drawString(60 + x, y, text)
        else:
            c.setFont("Helvetica", font_size)
            c.drawString(60, y, line)
        y -= 16
    c.save()


def row(desc, qty, unit, amount):
    return [(0, desc), (300, qty), (350, unit), (450, amount)]


HEADER = [(0, "Description"), (300, "Qty"), (350, "Unit price"), (450, "Amount")]

SAMPLES = {
    # 1. Clean, US-style dates, USD. Everything should pass.
    "01_clean_acme.pdf": [
        "ACME Supplies Ltd",
        "12 Harbour Road, Springfield",
        ("gap", 8),
        "INVOICE",
        "Invoice No: INV-2026-0142",
        "Invoice Date: 2026-11-03",
        "Due Date: 2026-12-03",
        "Bill to: Riverside City Council, Accounts Payable",
        ("gap", 10),
        HEADER,
        row("Copy paper A4 (box)", "3", "40.00", "120.00"),
        row("Toner cartridge black", "2", "85.50", "171.00"),
        row("Desk chair, mesh back", "1", "250.00", "250.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "541.00")],
        [(350, "Tax (10%)"), (450, "54.10")],
        [(350, "Total Due"), (450, "595.10")],
        ("gap", 8),
        "Currency: USD. Payment terms: 30 days.",
    ],
    # 2. European-style slash dates and a euro total. Date order is genuinely ambiguous.
    "02_slash_dates_eur.pdf": [
        "Northwind Traders GmbH",
        "INVOICE",
        "Invoice #: NW/7731",
        "Date: 05/03/2026",
        "Payment due: 04/04/2026",
        ("gap", 8),
        HEADER,
        row("Printer service visit", "1", "300.00", "300.00"),
        row("Replacement fuser unit", "1", "120.00", "120.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "420.00")],
        [(350, "VAT 19%"), (450, "79.80")],
        [(350, "Grand total"), (450, "499.80")],
        "All amounts in EUR (€).",
    ],
    # 3. Totals do not add up: tax is wrong (should be 180.00, shown 230.00 so total is 1250).
    "03_total_mismatch.pdf": [
        "Blue Harbour Print Co",
        "INVOICE",
        "Invoice No: BH-0088",
        "Invoice Date: 2026-10-20",
        "Due Date: 2026-11-19",
        ("gap", 8),
        HEADER,
        row("Banner print 2m x 1m", "4", "150.00", "600.00"),
        row("Poster print A1", "10", "40.00", "400.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "1000.00")],
        [(350, "VAT 18%"), (450, "230.00")],
        [(350, "Total"), (450, "1250.00")],
        "Currency: USD",
    ],
    # 4. No invoice number at all. Dates written as "12 Dec 2026".
    "04_no_invoice_number.pdf": [
        "Quill & Stone Stationers",
        "Tax Invoice",
        "Invoice Date: 12 Dec 2026",
        "Due: 11 Jan 2027",
        ("gap", 8),
        HEADER,
        row("Ring binders (pack of 10)", "5", "22.00", "110.00"),
        row("Whiteboard markers", "12", "3.25", "39.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "149.00")],
        [(350, "Tax 8%"), (450, "11.92")],
        [(350, "Amount due"), (450, "160.92")],
        "Currency: USD",
    ],
    # 5. Indian GST invoice: two tax lines (CGST + SGST), INR. Should pass.
    "05_gst_india.pdf": [
        "Sunrise Stationers Pvt Ltd",
        "GSTIN 27ABCDE1234F1Z5",
        "TAX INVOICE",
        "Invoice No: SS/2026/0455",
        "Invoice Date: 15-11-2026",
        ("gap", 8),
        HEADER,
        row("A4 Copier paper (ream)", "20", "250.00", "5000.00"),
        row("Gel pens (box of 12)", "10", "500.00", "5000.00"),
        ("gap", 6),
        [(350, "Taxable value"), (450, "10000.00")],
        [(350, "CGST 9%"), (450, "900.00")],
        [(350, "SGST 9%"), (450, "900.00")],
        [(350, "Total"), (450, "11800.00")],
        "Amounts in INR",
    ],
    # 6. Messy: a shipping charge sits between the subtotal and the total and is not in the checks.
    "06_shipping_not_itemised.pdf": [
        "Harbour Office Supplies",
        "21 Quay Street",
        "From: Harbour Office Supplies",
        "Invoice Number: HOS-5521",
        "Invoice Date: 2026-09-30",
        "Due Date: 2026-10-30",
        ("gap", 8),
        HEADER,
        row("Ergonomic keyboard", "2", "65.00", "130.00"),
        row("Wrist rest", "2", "12.00", "24.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "154.00")],
        [(350, "Shipping"), (450, "18.50")],
        [(350, "Tax 10%"), (450, "15.40")],
        [(350, "Total due"), (450, "187.90")],
        "Currency: USD",
    ],
    # 7. Line arithmetic wrong on one row: 3 x 40.00 shown as 130.00 (should be 120.00).
    "07_line_arithmetic_wrong.pdf": [
        "Acorn Facilities Ltd",
        "INVOICE",
        "Invoice No: AF-1190",
        "Invoice Date: 2026-12-01",
        "Due Date: 2026-12-31",
        ("gap", 8),
        HEADER,
        row("Cleaning service, November", "3", "40.00", "130.00"),
        row("Consumables", "1", "60.00", "60.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "190.00")],
        [(350, "Tax 10%"), (450, "19.00")],
        [(350, "Total due"), (450, "209.00")],
        "Currency: USD",
    ],
    # 8. Same vendor and invoice number as sample 01, different spacing and a different date format.
    # This is the "paid twice" case. Expected: HOLD.
    "08_duplicate_of_01.pdf": [
        "ACME Supplies Ltd",
        "INVOICE",
        "Invoice No: INV 2026 0142",
        "Invoice Date: 3 Nov 2026",
        "Due Date: 3 Dec 2026",
        ("gap", 8),
        HEADER,
        row("Copy paper A4 (box)", "3", "40.00", "120.00"),
        row("Toner cartridge black", "2", "85.50", "171.00"),
        row("Desk chair, mesh back", "1", "250.00", "250.00"),
        ("gap", 6),
        [(350, "Subtotal"), (450, "541.00")],
        [(350, "Tax (10%)"), (450, "54.10")],
        [(350, "Total Due"), (450, "595.10")],
        "Currency: USD",
    ],
    # 10. VAT-inclusive invoice with no subtotal line: items + VAT = total. Should pass.
    "10_vat_no_subtotal.pdf": [
        "Lakeside Catering Co",
        "INVOICE",
        "Invoice No: LC-2026-77",
        "Invoice Date: 2026-08-14",
        ("gap", 8),
        HEADER,
        row("Lunch for committee (20 covers)", "20", "20.00", "400.00"),
        row("Hire of crockery", "1", "100.00", "100.00"),
        ("gap", 6),
        [(350, "VAT 20%"), (450, "100.00")],
        [(350, "Total"), (450, "600.00")],
        "Currency: GBP",
    ],
}


NEW_SAMPLES = {
    # 12. Two-page invoice: table continues on page 2.
    "12_multipage_table.pdf": "multipage",

    # 13. Line items in non-standard column order: description, amount, qty, unit price.
    "13_columns_different_order.pdf": "difforder",

    # 14. Credit note: negative total, vendor and number present.
    "14_credit_note.pdf": "creditnote",

    # 15. Shipping as a line item row (not a summary line).
    "15_shipping_in_table.pdf": "shippingrow",

    # 16. Indian GST with IGST (single rate) instead of CGST+SGST.
    "16_gst_india_v2.pdf": "igst",

    # 17. European comma-decimal format (1.234,56 EUR).
    "17_european_comma_decimal.pdf": "eurodecimal",

    # 18. 90° rotated page (tests OCR path).
    "18_rotated_text.pdf": "rotated",

    # 19. Monospace/typewriter font, no grid, fields scattered.
    "19_handwritten_style.pdf": "typewriter",
}


def make_multipage_table(path):
    """Two-page invoice; table starts on page 1 and continues on page 2."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text, indent=60):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(indent, y, text)
        y -= 16

    def row_line(desc, qty, unit, amt):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(60, y, desc)
        c.drawString(310, y, qty)
        c.drawString(360, y, unit)
        c.drawString(450, y, amt)
        y -= 16

    line("PageSpan Supplies Ltd")
    line("INVOICE")
    line("Invoice No: PSL-2026-0001")
    line("Invoice Date: 2026-10-05")
    line("Due Date: 2026-11-04")
    y -= 8
    # Header
    c.setFont("Helvetica-Bold", 10)
    c.drawString(60, y, "Description")
    c.drawString(310, y, "Qty")
    c.drawString(360, y, "Unit price")
    c.drawString(450, y, "Amount")
    y -= 16
    c.setFont("Helvetica", 10)
    # Items on page 1
    for i in range(1, 7):
        row_line(f"Office item {i}", "2", "50.00", "100.00")
    # Page break
    c.showPage()
    y = height - 60
    # Items continued on page 2
    for i in range(7, 13):
        row_line(f"Office item {i}", "2", "50.00", "100.00")
    y -= 8
    c.setFont("Helvetica", 10)
    c.drawString(360, y, "Subtotal"); c.drawString(450, y, "1200.00"); y -= 16
    c.drawString(360, y, "Tax 10%"); c.drawString(450, y, "120.00"); y -= 16
    c.drawString(360, y, "Total Due"); c.drawString(450, y, "1320.00"); y -= 16
    c.drawString(60, y, "Currency: USD"); y -= 16
    c.save()


def make_diff_order(path):
    """Line items in order: description, amount, qty, unit price (non-standard)."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def txt(x, yy, text, bold=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10)
        c.drawString(x, yy, text)

    for t in ["ReOrder Stationery Co", "INVOICE",
              "Invoice No: RO-2026-0055", "Invoice Date: 2026-07-15", "Due Date: 2026-08-14"]:
        txt(60, y, t); y -= 16
    y -= 8
    # Non-standard header
    txt(60, y, "Description", bold=True)
    txt(310, y, "Amount", bold=True)
    txt(380, y, "Qty", bold=True)
    txt(430, y, "Unit price", bold=True)
    y -= 16
    items = [
        ("Whiteboard A2", "75.00", "1", "75.00"),
        ("Marker set", "24.00", "2", "12.00"),
    ]
    for desc, amt, qty, unit in items:
        txt(60, y, desc); txt(310, y, amt); txt(380, y, qty); txt(430, y, unit)
        y -= 16
    y -= 8
    txt(360, y, "Subtotal"); txt(450, y, "99.00"); y -= 16
    txt(360, y, "Tax 10%"); txt(450, y, "9.90"); y -= 16
    txt(360, y, "Total Due"); txt(450, y, "108.90"); y -= 16
    txt(60, y, "Currency: USD"); y -= 16
    c.save()


def make_credit_note(path):
    """Credit note with a negative total."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(60, y, text)
        y -= 16

    line("BlueSky Printers Ltd")
    line("CREDIT NOTE")
    line("Invoice No: CN-2026-0007")
    line("Invoice Date: 2026-09-10")
    y -= 8
    c.setFont("Helvetica-Bold", 10)
    c.drawString(60, y, "Description"); c.drawString(350, y, "Qty")
    c.drawString(400, y, "Unit price"); c.drawString(460, y, "Amount")
    y -= 16
    c.setFont("Helvetica", 10)
    c.drawString(60, y, "Returned: Banner print 2m x 1m")
    c.drawString(350, y, "2"); c.drawString(400, y, "-150.00"); c.drawString(460, y, "-300.00")
    y -= 16
    y -= 8
    c.drawString(360, y, "Subtotal"); c.drawString(460, y, "-300.00"); y -= 16
    c.drawString(360, y, "Tax 18%"); c.drawString(460, y, "-54.00"); y -= 16
    c.drawString(360, y, "Total"); c.drawString(460, y, "-354.00"); y -= 16
    c.drawString(60, y, "Currency: USD"); y -= 16
    c.save()


def make_shipping_in_table(path):
    """Shipping as a regular line item row in the item table."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(60, y, text)
        y -= 16

    line("Swift Logistics Co")
    line("INVOICE")
    line("Invoice No: SL-2026-0088")
    line("Invoice Date: 2026-11-20")
    line("Due Date: 2026-12-20")
    y -= 8
    c.setFont("Helvetica-Bold", 10)
    c.drawString(60, y, "Description"); c.drawString(310, y, "Qty")
    c.drawString(360, y, "Unit price"); c.drawString(450, y, "Amount")
    y -= 16
    rows = [
        ("Cardboard box (pack of 20)", "5", "12.00", "60.00"),
        ("Bubble wrap roll", "2", "15.00", "30.00"),
        ("Shipping & handling", "1", "25.00", "25.00"),
    ]
    c.setFont("Helvetica", 10)
    for desc, qty, unit, amt in rows:
        c.drawString(60, y, desc); c.drawString(310, y, qty)
        c.drawString(360, y, unit); c.drawString(450, y, amt)
        y -= 16
    y -= 8
    c.drawString(360, y, "Subtotal"); c.drawString(450, y, "115.00"); y -= 16
    c.drawString(360, y, "Tax 10%"); c.drawString(450, y, "11.50"); y -= 16
    c.drawString(360, y, "Total Due"); c.drawString(450, y, "126.50"); y -= 16
    c.drawString(60, y, "Currency: USD"); y -= 16
    c.save()


def make_igst(path):
    """Indian invoice with IGST (single rate) instead of CGST+SGST."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(60, y, text)
        y -= 16

    line("Apex Tech Solutions Pvt Ltd")
    line("GSTIN 29ABCDE1234F1Z5")
    line("TAX INVOICE")
    line("Invoice No: ATS/2026/0199")
    line("Invoice Date: 15 Nov 2026")
    y -= 8
    c.setFont("Helvetica-Bold", 10)
    c.drawString(60, y, "Description"); c.drawString(310, y, "Qty")
    c.drawString(360, y, "Unit price"); c.drawString(450, y, "Amount")
    y -= 16
    c.setFont("Helvetica", 10)
    rows = [
        ("USB-C hub 7-port", "10", "800.00", "8000.00"),
        ("Wireless keyboard", "5", "1200.00", "6000.00"),
    ]
    for desc, qty, unit, amt in rows:
        c.drawString(60, y, desc); c.drawString(310, y, qty)
        c.drawString(360, y, unit); c.drawString(450, y, amt)
        y -= 16
    y -= 8
    c.drawString(360, y, "Taxable value"); c.drawString(450, y, "14000.00"); y -= 16
    c.drawString(360, y, "IGST 18%"); c.drawString(450, y, "2520.00"); y -= 16
    c.drawString(360, y, "Total"); c.drawString(450, y, "16520.00"); y -= 16
    c.drawString(60, y, "Amounts in INR"); y -= 16
    c.save()


def make_european_comma_decimal(path):
    """European format: comma as decimal separator, period as thousands separator."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text):
        nonlocal y
        c.setFont("Helvetica", 10)
        c.drawString(60, y, text)
        y -= 16

    line("Eurodruck GmbH")
    line("RECHNUNG / INVOICE")
    line("Invoice No: ED-2026-0442")
    line("Rechnungsdatum / Invoice Date: 2026-08-20")
    line("Faellig bis / Due Date: 2026-09-19")
    y -= 8
    c.setFont("Helvetica-Bold", 10)
    c.drawString(60, y, "Bezeichnung"); c.drawString(310, y, "Mge")
    c.drawString(360, y, "Einzelpreis"); c.drawString(450, y, "Betrag")
    y -= 16
    c.setFont("Helvetica", 10)
    rows = [
        ("Druckpapier A4 (Karton)", "3", "35,00", "105,00"),
        ("Toner schwarz", "2", "89,50", "179,00"),
    ]
    for desc, qty, unit, amt in rows:
        c.drawString(60, y, desc); c.drawString(310, y, qty)
        c.drawString(360, y, unit); c.drawString(450, y, amt)
        y -= 16
    y -= 8
    c.drawString(360, y, "Zwischensumme"); c.drawString(450, y, "284,00"); y -= 16
    c.drawString(360, y, "MwSt. 19%"); c.drawString(450, y, "53,96"); y -= 16
    c.drawString(360, y, "Gesamtbetrag"); c.drawString(450, y, "337,96"); y -= 16
    c.drawString(60, y, "Alle Betraege in EUR."); y -= 16
    c.save()


def make_rotated_text(path):
    """Page with 90-degree rotated text to simulate a sideways scan."""
    import math
    c = canvas.Canvas(path, pagesize=A4)
    width, height = A4
    # Rotate the entire page 90 degrees
    c.saveState()
    c.translate(width, 0)
    c.rotate(90)
    # Now draw at the rotated coordinate space (effectively a landscape page drawn portrait)
    lines = [
        "Rotated Invoice Co",
        "INVOICE",
        "Invoice No: ROT-2026-0001",
        "Invoice Date: 2026-06-15",
        "Due Date: 2026-07-15",
        "",
        "Description              Qty   Unit price   Amount",
        "Paper reams               4    25.00        100.00",
        "Pens box                  2    15.00         30.00",
        "",
        "                         Subtotal          130.00",
        "                         Tax 10%            13.00",
        "                         Total Due         143.00",
        "Currency: USD",
    ]
    y = height - 60
    for ln in lines:
        c.setFont("Courier", 10)
        c.drawString(60, y, ln)
        y -= 16
    c.restoreState()
    c.save()


def make_typewriter_style(path):
    """Monospace/typewriter font, fields scattered without a table grid."""
    c = canvas.Canvas(path, pagesize=A4)
    _, height = A4
    y = height - 60

    def line(text, indent=60):
        nonlocal y
        c.setFont("Courier", 10)
        c.drawString(indent, y, text)
        y -= 16

    line("TYPEWRITE OFFICE SUPPLIES")
    line("----------------------------------------")
    line("")
    line("         I N V O I C E")
    line("")
    line("Invoice:  TWS-2026-0033")
    line("Date:     2026-10-01")
    line("Due:      2026-10-31")
    line("")
    line("Sold to:  Riverside City Council")
    line("          Accounts Payable, City Hall")
    line("")
    line("Item Description          Qty    Price    Amount")
    line("------------------------------------------------")
    line("Filing cabinet (2-drawer)   1   180.00   180.00")
    line("Manila folders (box 100)    2    18.00    36.00")
    line("Index tabs assorted         5     4.50    25.00")
    line("------------------------------------------------")
    line("                   Subtotal:            241.00")
    line("                   Tax  8%:              19.28")
    line("                   TOTAL DUE:           260.28")
    line("")
    line("Currency: USD")
    c.save()


def make_degraded_scan(src_pdf, dst_pdf):
    """Skew, add noise and lower the resolution, to imitate a poor photocopy."""
    import random
    from PIL import Image, ImageFilter
    with tempfile.TemporaryDirectory() as tmp:
        prefix = os.path.join(tmp, "p")
        subprocess.run(["pdftoppm", "-r", "110", "-png", "-singlefile", src_pdf, prefix], check=True)
        img = Image.open(prefix + ".png").convert("L")
        img = img.rotate(1.8, expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.8))
        rnd = random.Random(7)
        px = img.load()
        for _ in range(img.width * img.height // 60):
            x, y = rnd.randrange(img.width), rnd.randrange(img.height)
            px[x, y] = rnd.choice([0, 255])
        jpg = os.path.join(tmp, "degraded.jpg")
        img.save(jpg, quality=35)
        c = canvas.Canvas(dst_pdf, pagesize=A4)
        w, h = A4
        c.drawImage(ImageReader(jpg), 0, 0, width=w, height=h)
        c.save()


def _pdftoppm_available():
    import shutil
    return shutil.which("pdftoppm") is not None


def make_scan_of(src_pdf, dst_pdf):
    """Rasterise a text PDF and wrap the image in a new PDF with no text layer (a simulated scan)."""
    with tempfile.TemporaryDirectory() as tmp:
        prefix = os.path.join(tmp, "p")
        subprocess.run(["pdftoppm", "-r", "150", "-png", "-singlefile", src_pdf, prefix], check=True)
        c = canvas.Canvas(dst_pdf, pagesize=A4)
        w, h = A4
        c.drawImage(ImageReader(prefix + ".png"), 0, 0, width=w, height=h)
        c.save()


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, lines in SAMPLES.items():
        draw_invoice(os.path.join(OUT, name), lines)

    if _pdftoppm_available():
        make_scan_of(os.path.join(OUT, "01_clean_acme.pdf"), os.path.join(OUT, "09_scan_of_01.pdf"))
        make_degraded_scan(os.path.join(OUT, "01_clean_acme.pdf"), os.path.join(OUT, "11_degraded_scan_of_01.pdf"))
        print("wrote scan samples (09, 11) to", OUT)
    else:
        print("pdftoppm not found — skipping scan samples 09 and 11 (using existing files if present)")

    # New hard samples (12–19)
    make_multipage_table(os.path.join(OUT, "12_multipage_table.pdf"))
    make_diff_order(os.path.join(OUT, "13_columns_different_order.pdf"))
    make_credit_note(os.path.join(OUT, "14_credit_note.pdf"))
    make_shipping_in_table(os.path.join(OUT, "15_shipping_in_table.pdf"))
    make_igst(os.path.join(OUT, "16_gst_india_v2.pdf"))
    make_european_comma_decimal(os.path.join(OUT, "17_european_comma_decimal.pdf"))
    make_rotated_text(os.path.join(OUT, "18_rotated_text.pdf"))
    make_typewriter_style(os.path.join(OUT, "19_handwritten_style.pdf"))

    print("wrote samples to", OUT)


if __name__ == "__main__":
    main()
