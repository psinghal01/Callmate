"""
Ephemeral 'bring your own knowledge' for the public demo.
"""
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Request
from pydantic import BaseModel

from config import settings
from services import guardrails
from services.db import execute, fetch_one, parse_uuid, spawn_task
from services.rag import ingest_pdf, ingest_url
from services.upload_utils import read_pdf_upload, validate_public_url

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
    await execute(
        """
        INSERT INTO businesses (id, name, persona_name, tone, plan)
        VALUES ($1::uuid, $2, 'Mate', 'warm, professional, helpful', $3)
        """,
        bid,
        name[:80],
        EPHEMERAL_PLAN,
    )
    return bid


@router.post("/ingest-url", status_code=202)
async def ingest_url_demo(body: UrlBody, request: Request):
    url = await validate_public_url(body.url)
    peer = request.client.host if request.client else "unknown"
    ok, reason = await guardrails.try_ingest(guardrails.client_ip(request.headers, peer))
    if not ok:
        raise HTTPException(429, reason)
    name = body.name or _derive_name(url)
    bid = await _create_ephemeral_business(name)
    spawn_task(ingest_url(bid, url))
    return {"business_id": bid, "name": name, "status": "processing"}


@router.post("/ingest-pdf", status_code=202)
async def ingest_pdf_demo(request: Request, name: str = Form(None), file: UploadFile = File(...)):
    data = await read_pdf_upload(file, _MAX_PDF_BYTES, "8MB for the demo")
    peer = request.client.host if request.client else "unknown"
    ok, reason = await guardrails.try_ingest(guardrails.client_ip(request.headers, peer))
    if not ok:
        raise HTTPException(429, reason)
    biz_name = name or (file.filename or "document").rsplit(".", 1)[0]
    bid = await _create_ephemeral_business(biz_name)
    spawn_task(ingest_pdf(bid, file.filename or "document.pdf", data))
    return {"business_id": bid, "name": biz_name, "status": "processing"}


@router.get("/status/{business_id}")
async def ingest_status(business_id: str):
    bid = str(parse_uuid(business_id, "business_id"))
    biz = await fetch_one("SELECT id FROM businesses WHERE id = $1::uuid LIMIT 1", bid)
    if not biz:
        raise HTTPException(404, "Demo session not found")
    doc = await fetch_one(
        """
        SELECT status, chunk_count
        FROM documents
        WHERE business_id = $1::uuid
        ORDER BY created_at DESC
        LIMIT 1
        """,
        bid,
    )
    if not doc:
        return {"status": "processing", "chunks": 0}
    return {"status": doc["status"], "chunks": doc.get("chunk_count", 0)}


async def delete_ephemeral_business(business_id: str) -> None:
    try:
        await execute(
            "DELETE FROM businesses WHERE id = $1::uuid AND plan = $2",
            business_id,
            EPHEMERAL_PLAN,
        )
    except Exception as e:
        print(f"[Demo] cleanup error: {e}")


async def sweep_expired_ephemerals() -> None:
    if not settings.DATABASE_URL:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=_TTL_MINUTES)
    try:
        await execute(
            "DELETE FROM businesses WHERE plan = $1 AND created_at < $2",
            EPHEMERAL_PLAN,
            cutoff,
        )
    except Exception as e:
        print(f"[Demo] sweep error: {e}")
