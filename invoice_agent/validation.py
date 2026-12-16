"""Business rules. Plain Python, no model involved: same input, same answer, always."""
import datetime
import re
from decimal import Decimal

from .models import Invoice

ALLOWED_CURRENCIES = {"MXN", "USD", "EUR"}


def validate(invoice: Invoice, today: datetime.date | None = None) -> list[str]:
    """Return the list of problems found. An empty list means the invoice is fine."""
    today = today or datetime.date.today()
    issues = []

    for name, value in invoice:
        if value is None:
            issues.append(f"missing or unreadable field: {name}")

    for name in ("subtotal", "tax", "total"):
        value = getattr(invoice, name)
        if value is not None and value < 0:
            issues.append(f"negative amount: {name}")

    amounts = (invoice.subtotal, invoice.tax, invoice.total)
    if None not in amounts and invoice.subtotal + invoice.tax != invoice.total:
        issues.append(
            f"total mismatch: {invoice.subtotal} + {invoice.tax} = "
            f"{invoice.subtotal + invoice.tax}, but the invoice says {invoice.total}"
        )

    if invoice.date and invoice.date > today:
        issues.append(f"date is in the future: {invoice.date}")

    if invoice.currency and invoice.currency not in ALLOWED_CURRENCIES:
        issues.append(f"unsupported currency: {invoice.currency}")

    return issues


def check_grounding(invoice: Invoice, text: str) -> list[str]:
    """For model-extracted data: the number and the amounts must literally appear in the text.

    This catches values the model made up or "corrected" on its own.
    """
    issues = []
    if invoice.number and invoice.number not in text:
        issues.append("number does not appear in the document text")

    numbers_in_text = {
        Decimal(match.replace(",", "")) for match in re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    }
    for name in ("subtotal", "tax", "total"):
        value = getattr(invoice, name)
        if value is not None and abs(value) not in numbers_in_text:
            issues.append(f"{name} {value} does not appear in the document text")
    return issues
