"""
Ephemeral 'bring your own knowledge' for the public demo.

A visitor pastes a URL or drops a PDF -> we spin up a throwaway business row
(plan='ephemeral_demo'), ingest into it (single page / one PDF, kept fast),
and they talk to *their* Aria. Rows auto-delete on session end + a startup sweep,
so nothing persists and there's no account or multi-tenant liability.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Request
from pydantic import BaseModel

from services.db import get_db, run
from services.rag import ingest_url, ingest_pdf
from services import guardrails

router = APIRouter(prefix="/demo")

EPHEMERAL_PLAN = "ephemeral_demo"
_TTL_MINUTES = 60
_MAX_PDF_BYTES = 8 * 1024 * 1024


class UrlBody(BaseModel):
    url: str
    name: str | None = None


def _derive_name(url: str) -> str:
    try:
        host = urlparse(url).netloc.replace("www.", "")
        return host or "your business"
    except Exception:
        return "your business"


async def _create_ephemeral_business(name: str) -> str:
    bid = str(uuid.uuid4())
    db = get_db()
    await run(lambda: db.table("businesses").insert({
        "id": bid,
        "name": name[:80],
        "persona_name": "Aria",
        "tone": "warm, professional, helpful",
        "plan": EPHEMERAL_PLAN,
    }).execute())
    return bid


@router.post("/ingest-url")
async def ingest_url_demo(body: UrlBody, request: Request):
    ok, reason = await guardrails.try_ingest(guardrails.client_ip(request.headers))
    if not ok:
        raise HTTPException(429, reason)
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(400, "URL must start with http:// or https://")
    name = body.name or _derive_name(body.url)
    bid = await _create_ephemeral_business(name)
    asyncio.create_task(ingest_url(bid, body.url))
    return {"business_id": bid, "name": name, "status": "processing"}


@router.post("/ingest-pdf")
async def ingest_pdf_demo(request: Request, name: str = Form(None), file: UploadFile = File(...)):
    ok, reason = await guardrails.try_ingest(guardrails.client_ip(request.headers))
    if not ok:
        raise HTTPException(429, reason)
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    data = await file.read()
    if len(data) > _MAX_PDF_BYTES:
        raise HTTPException(400, "PDF too large — max 8MB for the demo")
    biz_name = name or file.filename.rsplit(".", 1)[0]
    bid = await _create_ephemeral_business(biz_name)
    asyncio.create_task(ingest_pdf(bid, file.filename, data))
    return {"business_id": bid, "name": biz_name, "status": "processing"}


@router.get("/status/{business_id}")
async def ingest_status(business_id: str):
    db = get_db()
    r = await run(lambda: db.table("documents")
        .select("status, chunk_count")
        .eq("business_id", business_id).execute())
    if not r.data:
        return {"status": "processing", "chunks": 0}
    doc = r.data[0]
    return {"status": doc["status"], "chunks": doc.get("chunk_count", 0)}


# ── Cleanup ───────────────────────────────────────────────────────────────────

async def delete_ephemeral_business(business_id: str) -> None:
    """Delete one ephemeral business (cascade removes its docs + chunks)."""
    db = get_db()
    try:
        await run(lambda: db.table("businesses")
            .delete().eq("id", business_id).eq("plan", EPHEMERAL_PLAN).execute())
    except Exception as e:
        print(f"[Demo] cleanup error: {e}")


async def sweep_expired_ephemerals() -> None:
    """Delete ephemeral businesses older than the TTL (orphan cleanup)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=_TTL_MINUTES)).isoformat()
    db = get_db()
    try:
        r = await run(lambda: db.table("businesses")
            .delete().eq("plan", EPHEMERAL_PLAN).lt("created_at", cutoff).execute())
        n = len(r.data) if r.data else 0
        if n:
            print(f"[Demo] swept {n} expired ephemeral businesses")
    except Exception as e:
        print(f"[Demo] sweep error: {e}")
