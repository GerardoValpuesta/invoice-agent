"""Read-only tools over the stored invoices. The agent and the MCP server share these."""
from decimal import Decimal

from . import db


def search_invoices(vendor: str = "", status: str = "") -> list[dict]:
    """List stored invoices. Filter by part of the vendor name and/or by status (approved, review, rejected). Leave a filter empty to skip it."""
    found = []
    for row in db.list_invoices(status or None):
        if vendor.lower() in (row["data"]["vendor"] or "").lower():
            found.append({"id": row["id"], "status": row["status"], **row["data"]})
    return found[:50]


def get_invoice(invoice_id: int) -> dict:
    """Get one invoice by id, including its validation issues and its audit history."""
    invoice = db.get_invoice(int(invoice_id))
    if invoice is None:
        return {"error": f"invoice {invoice_id} does not exist"}
    del invoice["source_text"]
    return invoice


def sum_totals(vendor: str = "", status: str = "approved") -> dict:
    """Count invoices and add up their totals per currency. Use this for any question about sums. status is approved, review or rejected."""
    result = {}
    for row in db.list_invoices(status or None):
        data = row["data"]
        if vendor.lower() not in (data["vendor"] or "").lower() or data["total"] is None:
            continue
        group = result.setdefault(data["currency"] or "unknown", {"count": 0, "total": Decimal(0)})
        group["count"] += 1
        group["total"] += Decimal(data["total"])
    return {cur: {"count": g["count"], "total": str(g["total"])} for cur, g in result.items()}


TOOLS = [search_invoices, get_invoice, sum_totals]
