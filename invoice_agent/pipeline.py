"""The whole life of an uploaded file: extract -> validate -> decide -> store."""
import json
from pathlib import Path

from . import db, extract
from .models import build_invoice
from .tracing import traced
from .validation import check_grounding, validate


def process(filename: str, data: bytes) -> dict:
    with traced("ingest", filename) as trace:
        uuid = None  # only a stamped CFDI has one
        kind = Path(filename).suffix.lower()
        if kind == ".xml":
            raw = extract.parse_xml(data)
            uuid = raw.get("uuid")
            invoice = build_invoice(raw)
            text = data.decode("utf-8", errors="replace")
            trace.step("parsed XML")
            issues = validate(invoice)
        elif kind == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("file does not look like a PDF")
            text = extract.pdf_to_text(data)
            trace.step(f"read {len(text)} characters from PDF")
            invoice = build_invoice(extract.extract_with_model(text, trace))
            trace.step("model extracted fields")
            issues = validate(invoice) + check_grounding(invoice, text)
        else:
            raise ValueError("only .xml and .pdf files are accepted")
        trace.step(f"validated: {len(issues)} issue(s)")

        invoice_id, status, issues = _store(filename, invoice, uuid, issues, text)
        trace.step(f"stored invoice {invoice_id} as {status}")
    return {"id": invoice_id, "status": status, "issues": issues,
            "data": invoice.model_dump(mode="json")}


def _store(filename, invoice, uuid, issues, text):
    with db.connect() as conn:
        # Take the write lock first, so two simultaneous uploads can't both pass the duplicate check.
        conn.execute("BEGIN IMMEDIATE")
        same_uuid = conn.execute(
            "SELECT id FROM invoices WHERE uuid = ? AND status != 'rejected' ORDER BY id", (uuid,)
        ).fetchone()
        if same_uuid:
            issues = issues + [f"duplicate of invoice #{same_uuid['id']} (UUID {uuid})"]
        elif invoice.number and invoice.vendor:
            duplicate = conn.execute(
                """SELECT id FROM invoices WHERE status != 'rejected'
                   AND json_extract(data, '$.number') = ? AND json_extract(data, '$.vendor') = ?""",
                (invoice.number, invoice.vendor),
            ).fetchone()
            if duplicate:
                issues = issues + [f"possible duplicate of invoice {duplicate['id']}"]

        status = "review" if issues else "approved"
        invoice_id = conn.execute(
            """INSERT INTO invoices (filename, status, data, issues, source_text, created_at, uuid)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (filename, status, invoice.model_dump_json(), json.dumps(issues), text, db.now(), uuid),
        ).lastrowid
        db.add_audit(conn, invoice_id, "received", filename)
        if issues:
            db.add_audit(conn, invoice_id, "sent_to_review", "; ".join(issues))
        else:
            db.add_audit(conn, invoice_id, "approved", "by rules: no issues found")
    return invoice_id, status, issues
