"""Fast tests. The model is faked, so Ollama doesn't need to be running."""
import datetime
import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from invoice_agent import agent, db, extract, llm, pipeline, synthetic, tools
from invoice_agent.api import app
from invoice_agent.models import build_invoice
from invoice_agent.tracing import Trace
from invoice_agent.validation import check_grounding, validate

GOOD = {"number": "A-1", "vendor": "Acme", "date": "2025-05-10", "currency": "MXN",
        "subtotal": "1000.00", "tax": "160.00", "total": "1160.00"}
TODAY = datetime.date(2026, 1, 1)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("INVOICE_DB", str(tmp_path / "test.db"))


def issues_for(**changes):
    return validate(build_invoice({**GOOD, **changes}), today=TODAY)


def test_valid_invoice_has_no_issues():
    assert issues_for() == []


@pytest.mark.parametrize("changes, expected", [
    ({"total": "1200.00"}, "total mismatch"),
    ({"number": ""}, "missing or unreadable field: number"),
    ({"total": "abc"}, "missing or unreadable field: total"),
    ({"total": "NaN"}, "missing or unreadable field: total"),
    ({"date": "2099-01-01"}, "date is in the future"),
    ({"tax": "-160.00", "total": "840.00"}, "negative amount: tax"),
    ({"currency": "GBP"}, "unsupported currency"),
])
def test_rules(changes, expected):
    assert any(expected in issue for issue in issues_for(**changes))


def test_decimal_has_no_float_surprises():
    assert issues_for(subtotal="0.10", tax="0.20", total="0.30") == []


def test_grounding_catches_a_value_that_is_not_in_the_text():
    text = "A-1 subtotal 1,000.00 tax 160.00 total 1,200.00"
    invoice = build_invoice(GOOD)  # as if the model had "corrected" the total to 1160
    assert check_grounding(invoice, text) == ["total 1160.00 does not appear in the document text"]


@pytest.mark.parametrize("raw, expected", [
    ("21,528.28", "21528.28"), ("-1,234,567", "-1234567"), ("160.00", "160.00"),
    ("1,5", "1,5"), ("1.234,56", "1.234,56"),
])
def test_thousands_separators(raw, expected):
    assert extract.drop_thousands_separators(raw) == expected


def test_xml_roundtrip():
    assert extract.parse_xml(synthetic.to_xml(GOOD)) == GOOD


@pytest.mark.parametrize("data", [
    b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaa">]><invoice>&a;</invoice>',
    '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "aaa">]><invoice>&a;</invoice>'.encode("utf-16"),
    b"<invoice><unclosed>",
    b"<other/>",
], ids=["entity", "utf16-entity", "malformed", "wrong-root"])
def test_xml_rejects_dangerous_or_broken_input(data):
    with pytest.raises(ValueError):
        extract.parse_xml(data)


def test_generated_pdf_is_readable():
    text = extract.pdf_to_text(synthetic.to_pdf(GOOD, 0))
    assert "Invoice number: A-1" in text and "1,160.00" in text


def test_clean_xml_is_approved():
    assert pipeline.process("a.xml", synthetic.to_xml(GOOD))["status"] == "approved"


def test_same_invoice_twice_goes_to_review():
    pipeline.process("a.xml", synthetic.to_xml(GOOD))
    result = pipeline.process("a.xml", synthetic.to_xml(GOOD))
    assert result["issues"] == ["possible duplicate of invoice 1"]


def test_pdf_with_fake_model(monkeypatch):
    monkeypatch.setattr(extract, "extract_with_model", lambda text, trace: GOOD)
    assert pipeline.process("a.pdf", synthetic.to_pdf(GOOD, 0))["status"] == "approved"


def test_bad_total_goes_to_review_and_can_be_decided_once():
    result = pipeline.process("bad.xml", synthetic.to_xml({**GOOD, "total": "1200.00"}))
    assert result["status"] == "review"
    assert db.decide(result["id"], "approved", "checked with vendor")
    assert not db.decide(result["id"], "rejected", "too late")
    events = [e["event"] for e in db.get_invoice(result["id"])["audit"]]
    assert events == ["received", "sent_to_review", "approved"]


@pytest.mark.parametrize("statement", ["UPDATE audit SET event = 'x'", "DELETE FROM audit"])
def test_audit_is_append_only(statement):
    pipeline.process("a.xml", synthetic.to_xml(GOOD))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with db.connect() as conn:
            conn.execute(statement)


def test_failed_run_still_leaves_a_trace():
    with pytest.raises(ValueError):
        pipeline.process("broken.xml", b"<invoice>")
    assert "malformed XML" in db.list_traces()[0]["error"]


def test_cost_uses_configured_prices(monkeypatch):
    monkeypatch.setenv("COST_PER_INPUT_TOKEN", "0.001")
    monkeypatch.setenv("COST_PER_OUTPUT_TOKEN", "0.002")
    trace = Trace()
    trace.input_tokens, trace.output_tokens = 100, 10
    assert trace.cost() == Decimal("0.120")


def test_sum_totals():
    pipeline.process("a.xml", synthetic.to_xml(GOOD))
    pipeline.process("b.xml", synthetic.to_xml({**GOOD, "number": "A-2"}))
    assert tools.sum_totals() == {"MXN": {"count": 2, "total": "2320.00"}}


def test_agent_runs_the_tool_the_model_asks_for(monkeypatch):
    replies = iter([
        {"role": "assistant", "tool_calls": [{"function": {"name": "sum_totals", "arguments": {}}}]},
        {"role": "assistant", "content": "done"},
    ])
    monkeypatch.setattr(llm, "chat", lambda messages, trace, **kw: next(replies))
    assert agent.ask("how much?") == "done"
    assert "tool call: sum_totals" in db.list_traces()[0]["steps"][0]


client = TestClient(app, base_url="http://127.0.0.1")


def upload(name, data, **headers):
    return client.post("/api/invoices", files={"file": (name, data)}, headers=headers)


def test_api_upload_and_approve():
    body = upload("bad.xml", synthetic.to_xml({**GOOD, "total": "1.00"})).json()
    response = client.post(f"/api/invoices/{body['id']}/approve", json={"note": "ok"})
    assert response.json()["status"] == "approved"
    assert client.post(f"/api/invoices/{body['id']}/reject", json={}).status_code == 409


@pytest.mark.parametrize("name, data, status", [
    ("notes.txt", b"hi", 415),
    ("fake.pdf", b"not a pdf", 422),
    ("huge.xml", b"x" * (5 * 1024 * 1024 + 1), 413),
], ids=["wrong-type", "fake-pdf", "too-big"])
def test_api_rejects_bad_uploads(name, data, status):
    assert upload(name, data).status_code == status


def test_api_blocks_cross_site_writes_and_foreign_hosts():
    assert upload("a.xml", b"<invoice/>", origin="http://evil.example").status_code == 403
    assert client.get("/api/invoices", headers={"host": "evil.example"}).status_code == 400


def _cfdi(total):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" TipoDeComprobante="I"
    Serie="A" Folio="15" Fecha="2026-01-10T09:30:00" Moneda="MXN"
    SubTotal="1000.00" Descuento="100.00" Total="{total}">
  <cfdi:Emisor Rfc="AAA010101AAA" Nombre="Synthetic Vendor SA"/>
  <cfdi:Impuestos TotalImpuestosTrasladados="144.00" TotalImpuestosRetenidos="90.00"/>
</cfdi:Comprobante>""".encode()


def test_cfdi_with_discount_and_withholding():
    from invoice_agent.extract import parse_xml
    from invoice_agent.models import build_invoice
    from invoice_agent.validation import validate

    invoice = build_invoice(parse_xml(_cfdi("954.00")))
    assert (invoice.number, invoice.vendor) == ("A15", "Synthetic Vendor SA")
    assert validate(invoice) == []
    assert any("total mismatch" in issue for issue in validate(build_invoice(parse_xml(_cfdi("999.00")))))


def test_cfdi_credit_note_is_rejected():
    from invoice_agent.extract import parse_xml

    data = _cfdi("954.00").replace(b'TipoDeComprobante="I"', b'TipoDeComprobante="E"')
    with pytest.raises(ValueError, match="income"):
        parse_xml(data)


def test_cfdi_non_finite_amount_is_unreadable():
    from invoice_agent.extract import parse_xml

    data = _cfdi("Infinity")
    assert parse_xml(data)["total"] is None
