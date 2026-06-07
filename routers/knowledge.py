import asyncio
from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from services.db import get_db, run
from services.rag import ingest_pdf, ingest_url, crawl_site

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class UrlRequest(BaseModel):
    business_id: str
    url: str


@router.get("/documents")
def list_documents(business_id: str):
    db = get_db()
    result = (
        db.table("documents")
        .select("id, name, source_type, source_url, status, chunk_count, created_at")
        .eq("business_id", business_id)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


@router.post("/upload")
async def upload_pdf(
    business_id: str = Form(...),
    file: UploadFile = File(...),
):
    if not file.filename.endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")

    file_bytes = await file.read()
    if len(file_bytes) > 20 * 1024 * 1024:  # 20MB cap
        raise HTTPException(400, "File too large — max 20MB")

    # Run ingestion in background so the response is immediate
    asyncio.create_task(ingest_pdf(business_id, file.filename, file_bytes))
    return {"status": "processing", "message": f"Ingesting {file.filename}"}


@router.post("/url")
async def ingest_from_url(body: UrlRequest):
    asyncio.create_task(ingest_url(body.business_id, body.url))
    return {"status": "processing", "message": f"Ingesting {body.url}"}


@router.post("/crawl")
async def crawl_website(body: UrlRequest):
    asyncio.create_task(crawl_site(body.business_id, body.url))
    return {"status": "processing", "message": f"Crawling {body.url} — all pages on same domain"}


@router.delete("/documents/{document_id}")
def delete_document(document_id: str):
    db = get_db()
    db.table("documents").delete().eq("id", document_id).execute()
    return {"status": "deleted"}
