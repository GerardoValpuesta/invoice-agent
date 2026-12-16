"""Synthetic invoices with known ground truth, for samples and evals. All data is fake.

Run `python -m invoice_agent.synthetic` to write a few files into samples/.
"""
import datetime
import random
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

VENDORS = ["Ferreteria El Roble SA", "Papeleria Norte SA", "Transportes Luna SC", "Cafe Jacaranda SA",
           "Acme Office Supplies LLC", "Blue River Software Inc", "Berlin Data GmbH", "Lumen Print Studio"]
CURRENCIES = ["MXN", "USD", "EUR"]
ERRORS = ["wrong_total", "missing_number", "future_date", "negative_tax", "bad_currency"]


def make_invoice(i: int, rng: random.Random, error: str | None) -> dict:
    subtotal = Decimal(rng.randint(10_000, 5_000_000)) / 100
    tax = (subtotal * Decimal("0.16")).quantize(Decimal("0.01"))
    invoice = {
        "number": f"F-2025-{i:04d}",
        "vendor": rng.choice(VENDORS),
        "date": str(datetime.date(2025, 1, 1) + datetime.timedelta(days=rng.randint(0, 364))),
        "currency": rng.choice(CURRENCIES),
        "subtotal": subtotal, "tax": tax, "total": subtotal + tax,
    }
    if error == "wrong_total":
        invoice["total"] += rng.choice([Decimal("0.90"), Decimal("40.00"), Decimal("100.00")])
    elif error == "missing_number":
        invoice["number"] = None
    elif error == "future_date":
        invoice["date"] = "2099-03-15"
    elif error == "negative_tax":
        invoice["tax"] = -tax
        invoice["total"] = subtotal - tax
    elif error == "bad_currency":
        invoice["currency"] = "GBP"
    return {k: (f"{v:.2f}" if isinstance(v, Decimal) else v) for k, v in invoice.items()}


def to_xml(invoice: dict) -> bytes:
    fields = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in invoice.items() if v is not None)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<invoice>\n{fields}</invoice>\n'.encode()


def to_pdf(invoice: dict, layout: int) -> bytes:
    money = {k: f"{Decimal(invoice[k]):,.2f}" for k in ("subtotal", "tax", "total")}
    number, vendor, date, currency = (invoice[k] for k in ("number", "vendor", "date", "currency"))
    if layout == 0:
        lines = ["INVOICE", f"Issued by: {vendor}", *([f"Invoice number: {number}"] if number else []),
                 f"Date: {date}", "Bill to: Example Customer", f"Currency: {currency}",
                 f"Subtotal: {money['subtotal']}", f"Tax (16%): {money['tax']}", f"Total: {money['total']}"]
    elif layout == 1:
        lines = ["FACTURA", vendor, *([f"Folio: {number}"] if number else []),
                 f"Fecha de emision: {date}", "Cliente: Cliente de Ejemplo",
                 f"Subtotal  {currency} {money['subtotal']}", f"IVA  {currency} {money['tax']}",
                 f"TOTAL A PAGAR  {currency} {money['total']}"]
    else:
        day = datetime.date.fromisoformat(date).strftime("%B %d, %Y")
        lines = [vendor, "Commercial invoice", *([f"Ref. {number}"] if number else []), day,
                 "Professional services", f"All amounts in {currency}",
                 f"Net amount ........ {money['subtotal']}", f"VAT ........ {money['tax']}",
                 f"Amount due ........ {money['total']}"]
    return text_to_pdf(lines)


def text_to_pdf(lines: list[str]) -> bytes:
    """Build a one-page PDF by hand. Enough for ASCII text; avoids a PDF library dependency."""
    def esc(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = "BT /F1 11 Tf 72 760 Td 16 TL " + " ".join(f"({esc(l)}) Tj T*" for l in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = "%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{n} 0 obj\n{obj}\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    pdf += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return pdf.encode("ascii")


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent.parent / "samples"
    folder.mkdir(exist_ok=True)
    rng = random.Random(7)
    files = {
        "invoice-ok.xml": to_xml(make_invoice(1, rng, None)),
        "invoice-bad-total.xml": to_xml(make_invoice(2, rng, "wrong_total")),
        "invoice-ok.pdf": to_pdf(make_invoice(3, rng, None), 0),
        "invoice-bad-total.pdf": to_pdf(make_invoice(4, rng, "wrong_total"), 1),
    }
    for name, data in files.items():
        (folder / name).write_bytes(data)
        print(folder / name)
