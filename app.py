import os
import tempfile

from flask import Flask, abort, render_template, request

from invoicecheck import pipeline

ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024  # 15 MB per upload


@app.get("/")
def index():
    return render_template("index.html", result=None, recent=pipeline.recent())


@app.post("/upload")
def upload():
    file = request.files.get("invoice")
    if not file or not file.filename:
        return render_template("index.html", result={"error": "Choose a file first.",
                                                     "decision": "REVIEW",
                                                     "decision_text": "Nothing processed"},
                               recent=pipeline.recent()), 400
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED:
        return render_template("index.html", result={"error": f"{ext or 'This file type'} is not supported. "
                                                              "Upload a PDF, PNG, JPG or TIFF.",
                                                     "decision": "REVIEW",
                                                     "decision_text": "Not processed"},
                               recent=pipeline.recent()), 415
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        file.save(tmp.name)
        path = tmp.name
    try:
        result = pipeline.process_file(path, os.path.basename(file.filename))
    finally:
        os.unlink(path)
    return render_template("index.html", result=result, recent=pipeline.recent())


@app.get("/invoice/<int:invoice_id>")
def invoice(invoice_id):
    result = pipeline.get_invoice(invoice_id)
    if result is None:
        abort(404)
    return render_template("index.html", result=result, recent=pipeline.recent())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), debug=False)
