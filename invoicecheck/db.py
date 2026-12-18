"""Database layer: schema migrations, connection factory, user and audit helpers.

Supports SQLite (default) and Postgres (when DATABASE_URL starts with 'postgres').
Migrations are functions applied in order; schema_versions tracks which have run.
"""
import os
import sqlite3
from datetime import datetime, timezone


DATABASE_URL = os.environ.get("DATABASE_URL", "")

# Whether to use Postgres (psycopg2) or SQLite.
USE_POSTGRES = DATABASE_URL.startswith("postgres")

DATA_DIR = os.environ.get("INVOICECHECK_DATA", os.path.join(os.path.dirname(__file__), "..", "data"))
SQLITE_PATH = os.path.join(DATA_DIR, "register.db")


# ---------------------------------------------------------------------------
# Connection factory
# ---------------------------------------------------------------------------

def get_conn():
    """Return an open database connection with row_factory set."""
    if USE_POSTGRES:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
        conn.autocommit = False
        return conn
    else:
        os.makedirs(DATA_DIR, exist_ok=True)
        conn = sqlite3.connect(SQLITE_PATH)
        conn.row_factory = sqlite3.Row
        return conn


def _placeholder():
    """Return the parameter placeholder for the active DB."""
    return "%s" if USE_POSTGRES else "?"


def _autoincrement():
    return "" if USE_POSTGRES else "AUTOINCREMENT"


# ---------------------------------------------------------------------------
# Migration helpers
# ---------------------------------------------------------------------------

def _ensure_schema_versions(conn):
    """Create the schema_versions table if it doesn't exist."""
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS schema_versions (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
            """)
        conn.commit()
    else:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_versions (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)
        conn.commit()


def _applied_versions(conn):
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute("SELECT version FROM schema_versions ORDER BY version")
            return {row[0] for row in cur.fetchall()}
    else:
        rows = conn.execute("SELECT version FROM schema_versions ORDER BY version").fetchall()
        return {r[0] for r in rows}


def _record_version(conn, version):
    p = _placeholder()
    ts = datetime.now(timezone.utc).isoformat()
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"INSERT INTO schema_versions (version, applied_at) VALUES ({p}, {p})", (version, ts))
        conn.commit()
    else:
        conn.execute(f"INSERT INTO schema_versions (version, applied_at) VALUES ({p}, {p})", (version, ts))
        conn.commit()


# ---------------------------------------------------------------------------
# Individual migrations
# ---------------------------------------------------------------------------

def _migration_1(conn):
    """Create invoices, users, and audit_log tables. Seed demo users."""
    from werkzeug.security import generate_password_hash

    ai = _autoincrement()

    if USE_POSTGRES:
        stmts = [
            """CREATE TABLE IF NOT EXISTS invoices (
                id SERIAL PRIMARY KEY,
                file_hash TEXT NOT NULL,
                original_name TEXT,
                vendor TEXT, vendor_key TEXT,
                invoice_number TEXT, number_key TEXT,
                total TEXT, currency TEXT,
                decision TEXT, result_json TEXT,
                created_at TEXT NOT NULL,
                sort_code TEXT, account_number TEXT, iban TEXT, bic TEXT,
                status TEXT DEFAULT 'pending',
                invoice_date TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('clerk','approver'))
            )""",
            """CREATE TABLE IF NOT EXISTS audit_log (
                id SERIAL PRIMARY KEY,
                invoice_id INTEGER,
                user_id INTEGER,
                action TEXT,
                from_value TEXT,
                to_value TEXT,
                timestamp TEXT NOT NULL
            )""",
        ]
        with conn.cursor() as cur:
            for stmt in stmts:
                cur.execute(stmt)
        conn.commit()
    else:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY {ai},
            file_hash TEXT NOT NULL,
            original_name TEXT,
            vendor TEXT, vendor_key TEXT,
            invoice_number TEXT, number_key TEXT,
            total TEXT, currency TEXT,
            decision TEXT, result_json TEXT,
            created_at TEXT NOT NULL,
            sort_code TEXT, account_number TEXT, iban TEXT, bic TEXT,
            status TEXT DEFAULT 'pending',
            invoice_date TEXT
        )""")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY {ai},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('clerk','approver'))
        )""")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY {ai},
            invoice_id INTEGER,
            user_id INTEGER,
            action TEXT,
            from_value TEXT,
            to_value TEXT,
            timestamp TEXT NOT NULL
        )""")
        conn.commit()

    # Seed demo users if not already present.
    for username, password, role in [("clerk", "clerk123", "clerk"), ("approver", "approver123", "approver")]:
        existing = get_user_by_username(conn, username)
        if not existing:
            ph = generate_password_hash(password, method="pbkdf2:sha256")
            p = _placeholder()
            if USE_POSTGRES:
                with conn.cursor() as cur:
                    cur.execute(
                        f"INSERT INTO users (username, password_hash, role) VALUES ({p},{p},{p})",
                        (username, ph, role)
                    )
                conn.commit()
            else:
                conn.execute(
                    f"INSERT INTO users (username, password_hash, role) VALUES ({p},{p},{p})",
                    (username, ph, role)
                )
                conn.commit()


def _migration_2(conn):
    """Add status, invoice_date columns to invoices if they don't exist (upgrade path for pre-migration DBs)."""
    if USE_POSTGRES:
        with conn.cursor() as cur:
            for col, defn in [("status", "TEXT DEFAULT 'pending'"), ("invoice_date", "TEXT")]:
                try:
                    cur.execute(f"ALTER TABLE invoices ADD COLUMN {col} {defn}")
                    conn.commit()
                except Exception:
                    conn.rollback()
    else:
        for col, defn in [("status", "TEXT DEFAULT 'pending'"), ("invoice_date", "TEXT")]:
            try:
                conn.execute(f"ALTER TABLE invoices ADD COLUMN {col} {defn}")
                conn.commit()
            except sqlite3.OperationalError:
                pass  # column already exists


# Registry of migrations in order.
MIGRATIONS = [
    (1, _migration_1),
    (2, _migration_2),
]


def apply_migrations(conn):
    """Apply any pending migrations in order."""
    _ensure_schema_versions(conn)
    applied = _applied_versions(conn)
    for version, fn in MIGRATIONS:
        if version not in applied:
            fn(conn)
            _record_version(conn, version)


# ---------------------------------------------------------------------------
# Initialise on import
# ---------------------------------------------------------------------------

def init_db():
    """Open a connection, run migrations, close."""
    conn = get_conn()
    try:
        apply_migrations(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# User helpers
# ---------------------------------------------------------------------------

def get_user_by_username(conn, username):
    p = _placeholder()
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM users WHERE username = {p}", (username,))
            row = cur.fetchone()
        return dict(row) if row else None
    else:
        row = conn.execute(f"SELECT * FROM users WHERE username = {p}", (username,)).fetchone()
        return dict(row) if row else None


def get_user_by_id(conn, user_id):
    p = _placeholder()
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM users WHERE id = {p}", (user_id,))
            row = cur.fetchone()
        return dict(row) if row else None
    else:
        row = conn.execute(f"SELECT * FROM users WHERE id = {p}", (user_id,)).fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# Audit log helpers
# ---------------------------------------------------------------------------

def append_audit(conn, invoice_id, user_id, action, from_value, to_value):
    p = _placeholder()
    ts = datetime.now(timezone.utc).isoformat()
    sql = (
        f"INSERT INTO audit_log (invoice_id, user_id, action, from_value, to_value, timestamp) "
        f"VALUES ({p},{p},{p},{p},{p},{p})"
    )
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(sql, (invoice_id, user_id, action, from_value, to_value, ts))
        conn.commit()
    else:
        conn.execute(sql, (invoice_id, user_id, action, from_value, to_value, ts))
        conn.commit()


def get_audit_for_invoice(conn, invoice_id):
    p = _placeholder()
    sql = (
        "SELECT a.*, u.username FROM audit_log a "
        "LEFT JOIN users u ON u.id = a.user_id "
        f"WHERE a.invoice_id = {p} ORDER BY a.id"
    )
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(sql, (invoice_id,))
            rows = cur.fetchall()
        return [dict(r) for r in rows]
    else:
        rows = conn.execute(sql, (invoice_id,)).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Invoice status helpers
# ---------------------------------------------------------------------------

def get_invoice_row(conn, invoice_id):
    p = _placeholder()
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM invoices WHERE id = {p}", (invoice_id,))
            row = cur.fetchone()
        return dict(row) if row else None
    else:
        row = conn.execute(f"SELECT * FROM invoices WHERE id = {p}", (invoice_id,)).fetchone()
        return dict(row) if row else None


def set_invoice_status(conn, invoice_id, status):
    p = _placeholder()
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE invoices SET status = {p} WHERE id = {p}", (status, invoice_id))
        conn.commit()
    else:
        conn.execute(f"UPDATE invoices SET status = {p} WHERE id = {p}", (status, invoice_id))
        conn.commit()


def get_approved_invoices(conn):
    sql = "SELECT * FROM invoices WHERE status = 'approved' ORDER BY id"
    if USE_POSTGRES:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        return [dict(r) for r in rows]
    else:
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


def db_ping(conn):
    """Return True if DB connection is alive."""
    try:
        if USE_POSTGRES:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        else:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False
