import datetime
from decimal import Decimal

from pydantic import BaseModel, ValidationError


# Every field is optional on purpose: a missing value is not a crash,
# it is a reason to send the invoice to a human.
class Invoice(BaseModel):
    number: str | None = None
    vendor: str | None = None
    date: datetime.date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None


def build_invoice(raw: dict) -> Invoice:
    """Turn raw extracted values into an Invoice. Values that don't parse become None."""
    clean = {}
    for name in Invoice.model_fields:
        value = raw.get(name)
        if isinstance(value, str):
            value = value.strip() or None
        try:
            Invoice(**{name: value})
        except ValidationError:
            value = None
        clean[name] = value
    return Invoice(**clean)
