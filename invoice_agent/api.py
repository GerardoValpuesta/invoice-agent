"""HTTP layer: the dashboard and a small JSON API. No business logic here."""
import os
import urllib.error
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from pypdf.errors import PyPdfError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import agent, db, pipeline

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
INDEX = Path(__file__).parent / "static" / "index.html"

app = FastAPI(title="Invoice Agent")
# There is no login, so only answer to local host names (this blocks DNS rebinding).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def block_cross_site_writes(request: Request, call_next):
    # A web page open in another tab must not be able to approve invoices on localhost.
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and urlparse(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "cross-site request blocked"}, status_code=403)
    return await call_next(request)


@app.get("/")
def dashboard():
    return FileResponse(INDEX)


# Plain "def" endpoints: FastAPI runs them in a thread, so a slow model call doesn't freeze the server.
@app.post("/api/invoices")
def upload(file: UploadFile):
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file is larger than 5 MB")
    name = file.filename or ""
    if not name.lower().endswith((".xml", ".pdf")):
        raise HTTPException(415, "only .xml and .pdf files are accepted")
    try:
        return pipeline.process(name, data)
    except urllib.error.URLError as error:
        raise HTTPException(503, f"Ollama is not available: {error}")
    except (ValueError, PyPdfError) as error:
        raise HTTPException(422, f"could not read the file: {error}")


@app.get("/api/invoices")
def invoices(status: str | None = None):
    return db.list_invoices(status)


@app.get("/api/invoices/{invoice_id}")
def invoice_detail(invoice_id: int):
    invoice = db.get_invoice(invoice_id)
    if invoice is None:
        raise HTTPException(404, "invoice not found")
    return invoice


class Decision(BaseModel):
    note: str = Field("", max_length=500)


def _decide(invoice_id: int, status: str, note: str):
    try:
        changed = db.decide(invoice_id, status, note)
    except db.DuplicateApproval as error:
        raise HTTPException(409, str(error))
    if not changed:
        raise HTTPException(409, "invoice does not exist or is not waiting for review")
    return db.get_invoice(invoice_id)


@app.post("/api/invoices/{invoice_id}/approve")
def approve(invoice_id: int, decision: Decision):
    return _decide(invoice_id, "approved", decision.note)


@app.post("/api/invoices/{invoice_id}/reject")
def reject(invoice_id: int, decision: Decision):
    return _decide(invoice_id, "rejected", decision.note)


@app.get("/api/traces")
def traces():
    return {"metrics": db.metrics(), "traces": db.list_traces()}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@app.post("/api/ask")
def ask(body: Question):
    try:
        return {"answer": agent.ask(body.question)}
    except urllib.error.URLError as error:
        raise HTTPException(503, f"Ollama is not available: {error}")
    except RuntimeError as error:
        raise HTTPException(502, str(error))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
