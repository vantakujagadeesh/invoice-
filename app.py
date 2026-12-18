"""Flask application — Phase 3: batch upload, login/roles, audit log, exports, health."""
import csv
import io
import json
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import wraps

import flask
from flask import (
    Flask, abort, jsonify, redirect, render_template, request, url_for,
    make_response, flash
)
from flask_login import (
    LoginManager, UserMixin, current_user, login_required,
    login_user, logout_user,
)
from werkzeug.security import check_password_hash

from invoicecheck import pipeline
from invoicecheck.db import (
    append_audit, get_audit_for_invoice, get_approved_invoices,
    get_conn, get_dashboard_stats, get_invoice_row, get_user_by_id, get_user_by_username,
    init_db, set_invoice_status, db_ping,
)

DATA_DIR = os.environ.get("INVOICECHECK_DATA", os.path.join(os.path.dirname(__file__), "data"))

ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB (zip batches can be larger)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-prod")

# ---------------------------------------------------------------------------
# DB init on startup
# ---------------------------------------------------------------------------
with app.app_context():
    init_db()

# ---------------------------------------------------------------------------
# Flask-Login setup
# ---------------------------------------------------------------------------

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."


class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.role = row["role"]
        self.password_hash = row["password_hash"]


@login_manager.user_loader
def load_user(user_id):
    conn = get_conn()
    try:
        row = get_user_by_id(conn, int(user_id))
    finally:
        conn.close()
    return User(row) if row else None


# ---------------------------------------------------------------------------
# Role decorator
# ---------------------------------------------------------------------------

def approver_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != "approver":
            abort(403)
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Batch job state (in-memory, lost on restart — acceptable for prototype)
# ---------------------------------------------------------------------------

_batch_jobs: dict[str, dict] = {}
_executor = ThreadPoolExecutor(max_workers=4)


def _run_batch_job(job_id: str, tasks: list[tuple[str, str]]):
    """Process each (tmp_path, original_name) pair and record results."""
    for tmp_path, original_name in tasks:
        try:
            result = pipeline.process_file(tmp_path, original_name)
        except Exception as exc:
            result = {
                "error": str(exc),
                "decision": "REVIEW",
                "decision_text": "Processing error",
                "original_name": original_name,
            }
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        _batch_jobs[job_id]["results"].append(result)
        _batch_jobs[job_id]["done"] += 1


# ---------------------------------------------------------------------------
# Routes: auth
# ---------------------------------------------------------------------------

@app.get("/login")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    return render_template("login.html")


@app.post("/login")
def login_post():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    conn = get_conn()
    try:
        row = get_user_by_username(conn, username)
    finally:
        conn.close()
    if not row or not check_password_hash(row["password_hash"], password):
        flash("Invalid username or password.")
        return render_template("login.html"), 401
    login_user(User(row))
    next_url = request.args.get("next") or url_for("index")
    return redirect(next_url)


@app.get("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Routes: single-file upload and invoice view
# ---------------------------------------------------------------------------

@app.get("/")
@login_required
def index():
    return render_template("index.html", result=None, recent=pipeline.recent())


@app.post("/upload")
@login_required
def upload():
    file = request.files.get("invoice")
    if not file or not file.filename:
        return render_template("index.html",
                               result={"error": "Choose a file first.",
                                       "decision": "REVIEW",
                                       "decision_text": "Nothing processed"},
                               recent=pipeline.recent()), 400
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED:
        return render_template("index.html",
                               result={"error": f"{ext or 'This file type'} is not supported. "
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
@login_required
def invoice(invoice_id):
    result = pipeline.get_invoice(invoice_id)
    if result is None:
        abort(404)
    # Attach current DB status so the UI can show action buttons.
    conn = get_conn()
    try:
        row = get_invoice_row(conn, invoice_id)
    finally:
        conn.close()
    if row:
        result["status"] = row.get("status") or "pending"
    # Check whether page images are stored for the side-by-side viewer.
    file_hash = result.get("file_hash") or (row.get("file_hash") if row else None)
    pages = []
    if file_hash:
        pages_dir = os.path.join(DATA_DIR, "pages", file_hash)
        if os.path.isdir(pages_dir):
            import glob as _glob
            png_files = sorted(_glob.glob(os.path.join(pages_dir, "page-*.png")))
            pages = [
                url_for("serve_page", file_hash=file_hash,
                        filename=os.path.basename(p))
                for p in png_files
            ]
    result["_pages"] = pages
    result["_file_hash"] = file_hash
    return render_template("index.html", result=result, recent=pipeline.recent())


# ---------------------------------------------------------------------------
# Routes: batch upload (Task 7)
# ---------------------------------------------------------------------------

@app.post("/batch_upload")
@login_required
def batch_upload():
    import zipfile

    files = request.files.getlist("invoice")
    if not files or all(not f.filename for f in files):
        return jsonify({"error": "No files provided."}), 400

    tasks: list[tuple[str, str]] = []

    for file in files:
        if not file.filename:
            continue
        ext = os.path.splitext(file.filename)[1].lower()

        if ext == ".zip":
            # Extract zip and queue individual files.
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as ztmp:
                file.save(ztmp.name)
                ztmp_path = ztmp.name
            try:
                with zipfile.ZipFile(ztmp_path) as zf:
                    for member in zf.namelist():
                        member_ext = os.path.splitext(member)[1].lower()
                        if member_ext not in ALLOWED:
                            continue
                        with zf.open(member) as mf:
                            with tempfile.NamedTemporaryFile(suffix=member_ext, delete=False) as mtmp:
                                mtmp.write(mf.read())
                                tasks.append((mtmp.name, os.path.basename(member)))
            finally:
                os.unlink(ztmp_path)
        elif ext in ALLOWED:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                file.save(tmp.name)
                tasks.append((tmp.name, os.path.basename(file.filename)))
        # Silently skip unsupported extensions inside batches.

    if not tasks:
        return jsonify({"error": "No supported files found."}), 400

    job_id = str(uuid.uuid4())
    _batch_jobs[job_id] = {"total": len(tasks), "done": 0, "results": []}
    _executor.submit(_run_batch_job, job_id, tasks)
    return jsonify({"job_id": job_id})


@app.get("/batch/<job_id>")
@login_required
def batch_status(job_id):
    job = _batch_jobs.get(job_id)
    if job is None:
        abort(404)
    return jsonify({
        "total": job["total"],
        "done": job["done"],
        "results": job["results"],
    })


# ---------------------------------------------------------------------------
# Routes: workflow actions (Task 8)
# ---------------------------------------------------------------------------

@app.post("/invoice/<int:invoice_id>/action")
@login_required
def invoice_action(invoice_id):
    action = request.form.get("action", "").strip()
    conn = get_conn()
    try:
        row = get_invoice_row(conn, invoice_id)
        if row is None:
            abort(404)

        current_status = row.get("status") or "pending"
        decision = row.get("decision") or ""

        # Clerk: can set status to 'checked' on REVIEW invoices.
        if current_user.role == "clerk":
            if action != "checked":
                abort(403)
            if decision != "REVIEW":
                flash("Clerks can only mark REVIEW invoices as checked.")
                return redirect(url_for("invoice", invoice_id=invoice_id))

        # Approver: can approve or reject non-HOLD invoices.
        elif current_user.role == "approver":
            if action not in ("approved", "rejected"):
                abort(403)
            if decision == "HOLD":
                flash("HOLD invoices cannot be approved.")
                return redirect(url_for("invoice", invoice_id=invoice_id))
        else:
            abort(403)

        set_invoice_status(conn, invoice_id, action)
        append_audit(conn, invoice_id, current_user.id, action, current_status, action)
    finally:
        conn.close()

    flash(f"Invoice #{invoice_id} marked as {action}.")
    return redirect(url_for("invoice", invoice_id=invoice_id))


@app.get("/invoice/<int:invoice_id>/audit")
@login_required
def invoice_audit(invoice_id):
    conn = get_conn()
    try:
        row = get_invoice_row(conn, invoice_id)
        if row is None:
            abort(404)
        log = get_audit_for_invoice(conn, invoice_id)
    finally:
        conn.close()
    return render_template("audit.html", invoice_id=invoice_id, log=log)


# ---------------------------------------------------------------------------
# Routes: exports (Task 9)
# ---------------------------------------------------------------------------

@app.get("/export/csv")
@login_required
@approver_required
def export_csv():
    conn = get_conn()
    try:
        rows = get_approved_invoices(conn)
    finally:
        conn.close()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "original_name", "vendor", "invoice_number", "total", "currency",
                     "decision", "status", "created_at"])
    for r in rows:
        writer.writerow([r.get("id"), r.get("original_name"), r.get("vendor"),
                         r.get("invoice_number"), r.get("total"), r.get("currency"),
                         r.get("decision"), r.get("status"), r.get("created_at")])
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "text/csv"
    response.headers["Content-Disposition"] = "attachment; filename=approved_invoices.csv"
    return response


@app.get("/export/json")
@login_required
@approver_required
def export_json():
    conn = get_conn()
    try:
        rows = get_approved_invoices(conn)
    finally:
        conn.close()
    # Strip result_json blob from export; keep structured fields.
    invoices = []
    for r in rows:
        invoices.append({
            "id": r.get("id"),
            "original_name": r.get("original_name"),
            "vendor": r.get("vendor"),
            "invoice_number": r.get("invoice_number"),
            "total": r.get("total"),
            "currency": r.get("currency"),
            "decision": r.get("decision"),
            "status": r.get("status"),
            "created_at": r.get("created_at"),
        })
    payload = {"schema_version": 1, "invoices": invoices}
    response = make_response(json.dumps(payload, indent=2))
    response.headers["Content-Type"] = "application/json"
    response.headers["Content-Disposition"] = "attachment; filename=approved_invoices.json"
    return response


# ---------------------------------------------------------------------------
# Routes: dashboard (Task 11)
# ---------------------------------------------------------------------------

@app.get("/dashboard")
@login_required
def dashboard():
    conn = get_conn()
    try:
        stats = get_dashboard_stats(conn)
    finally:
        conn.close()
    return render_template("dashboard.html", stats=stats)


# ---------------------------------------------------------------------------
# Routes: page image server (Task 12)
# ---------------------------------------------------------------------------

@app.get("/pages/<file_hash>/<filename>")
@login_required
def serve_page(file_hash, filename):
    """Serve a stored page PNG or original PDF from data/pages/<hash>/."""
    import re as _re
    # Reject path traversal: hash must be hex, filename must be simple.
    if not _re.fullmatch(r"[0-9a-f]{64}", file_hash):
        abort(400)
    if not _re.fullmatch(r"[\w\-]+\.(png|pdf)", filename):
        abort(400)
    pages_root = os.path.join(DATA_DIR, "pages")
    return flask.send_from_directory(os.path.join(pages_root, file_hash), filename)


# ---------------------------------------------------------------------------
# Routes: health (Task 10)
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    try:
        conn = get_conn()
        try:
            ok = db_ping(conn)
        finally:
            conn.close()
        db_status = "ok" if ok else "error"
    except Exception:
        db_status = "error"
    return jsonify({"status": "ok", "db": db_status, "version": "1.0.0"})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), debug=False)
