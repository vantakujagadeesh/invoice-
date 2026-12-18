"""Turn an uploaded file into plain text.

Order of preference:
1. PDF text layer (pdftotext -layout keeps table columns aligned).
2. OCR for scanned PDFs or images (pdftoppm + tesseract).
3. Plain text files are read directly.

Returns (text, method) where method says how the text was obtained. The
method is shown to the clerk, because OCR text is less reliable than a text layer.
"""
import os
import subprocess
import tempfile

MIN_TEXT_CHARS = 40  # below this we assume the PDF is a scan with no text layer

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}


class ExtractionError(Exception):
    pass


def _run(cmd, timeout=120):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, check=True).stdout
    except subprocess.CalledProcessError as exc:
        raise ExtractionError(f"{cmd[0]} failed: {exc.stderr.decode(errors='ignore')[:200]}")
    except FileNotFoundError:
        raise ExtractionError(f"{cmd[0]} is not installed on this server")
    except subprocess.TimeoutExpired:
        raise ExtractionError(f"{cmd[0]} timed out")


def _pdf_text_layer(path):
    return _run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"]).decode("utf-8", "ignore")


def _ocr_pdf(path, workdir):
    prefix = os.path.join(workdir, "page")
    _run(["pdftoppm", "-r", "300", "-png", path, prefix])
    pages = sorted(f for f in os.listdir(workdir) if f.startswith("page") and f.endswith(".png"))
    if not pages:
        raise ExtractionError("could not render any page of the PDF")
    texts = [_ocr_image(os.path.join(workdir, p)) for p in pages]
    return "\n".join(texts)


def _ocr_image(path):
    # --psm 6: assume a uniform block of text, which suits invoices better than auto layout.
    return _run(["tesseract", path, "-", "--psm", "6"]).decode("utf-8", "ignore")


def extract_text(path):
    """Return (text, method). method is one of: text-layer, ocr, plain-text."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".txt":
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read(), "plain-text"

    if ext in IMAGE_EXTS:
        return _ocr_image(path), "ocr"

    if ext == ".pdf":
        text = _pdf_text_layer(path)
        if len(text.strip()) >= MIN_TEXT_CHARS:
            return text, "text-layer"
        with tempfile.TemporaryDirectory() as tmp:
            return _ocr_pdf(path, tmp), "ocr"

    raise ExtractionError(f"unsupported file type: {ext or 'no extension'}")
