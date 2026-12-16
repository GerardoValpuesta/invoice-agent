"""SQLite storage: invoices, an append-only audit log and one trace per run."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "invoices.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('approved', 'review', 'rejected')),
    data TEXT NOT NULL,
    issues TEXT NOT NULL,
    source_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    event TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TABLE IF NOT EXISTS traces (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    steps TEXT NOT NULL,
    error TEXT,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    """Open a connection; commit if the block succeeds, roll back if it raises."""
    path = Path(os.getenv("INVOICE_DB", DEFAULT_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def add_audit(conn, invoice_id: int, event: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit (invoice_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
        (invoice_id, event, detail, now()),
    )


def _to_dict(row: sqlite3.Row) -> dict:
    invoice = dict(row)
    invoice["data"] = json.loads(invoice["data"])
    invoice["issues"] = json.loads(invoice["issues"])
    return invoice


def list_invoices(status: str | None = None) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM invoices WHERE ? IS NULL OR status = ? ORDER BY id DESC", (status, status)
        ).fetchall()
    return [_to_dict(row) for row in rows]


def get_invoice(invoice_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if row is None:
            return None
        events = conn.execute(
            "SELECT event, detail, created_at FROM audit WHERE invoice_id = ? ORDER BY id", (invoice_id,)
        ).fetchall()
    return {**_to_dict(row), "audit": [dict(e) for e in events]}


def decide(invoice_id: int, decision: str, note: str) -> bool:
    """Apply a human decision. Returns False if the invoice was not waiting for review."""
    with connect() as conn:
        # "AND status = 'review'" makes a double click or two reviewers safe: only one wins.
        changed = conn.execute(
            "UPDATE invoices SET status = ? WHERE id = ? AND status = 'review'", (decision, invoice_id)
        ).rowcount
        if changed:
            add_audit(conn, invoice_id, decision, f"by human. {note}".strip())
    return bool(changed)


def list_traces(limit: int = 50) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM traces ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(row), "steps": json.loads(row["steps"])} for row in rows]


def metrics() -> dict:
    with connect() as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS runs, COUNT(error) AS errors,
                      COALESCE(SUM(input_tokens), 0) AS input_tokens,
                      COALESCE(SUM(output_tokens), 0) AS output_tokens,
                      COALESCE(SUM(cost), 0) AS cost,
                      COALESCE(ROUND(AVG(latency_ms)), 0) AS avg_latency_ms
               FROM traces"""
        ).fetchone()
    return dict(row)
