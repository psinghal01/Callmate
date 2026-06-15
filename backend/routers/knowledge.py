from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from services.auth import require_admin_api_key
from services.db import execute, fetch_all, fetch_one, is_zero_rows, parse_uuid, spawn_task
from services.rag import ingest_pdf, ingest_url, crawl_site
from services.upload_utils import read_pdf_upload, validate_public_url

router = APIRouter(
    prefix="/api/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(require_admin_api_key)],
)

_MAX_PDF_BYTES = 20 * 1024 * 1024


async def _ensure_business_exists(bid: str) -> None:
    row = await fetch_one("SELECT id FROM businesses WHERE id = $1::uuid LIMIT 1", bid)
    if not row:
        raise HTTPException(404, "Business not found")


class UrlRequest(BaseModel):
    business_id: str
    url: str


@router.get("/documents")
async def list_documents(business_id: str):
    bid = str(parse_uuid(business_id, "business_id"))
    return await fetch_all(
        """
        SELECT id, name, source_type, source_url, status, chunk_count, created_at
        FROM documents
        WHERE business_id = $1::uuid
        ORDER BY created_at DESC
        """,
        bid,
    )


@router.post("/upload", status_code=202)
async def upload_pdf(
    business_id: str = Form(...),
    file: UploadFile = File(...),
):
    bid = str(parse_uuid(business_id, "business_id"))
    await _ensure_business_exists(bid)
    file_bytes = await read_pdf_upload(file, _MAX_PDF_BYTES, "20MB")
    filename = file.filename or "document.pdf"

    spawn_task(ingest_pdf(bid, filename, file_bytes))
    return {"status": "processing", "message": f"Ingesting {filename}"}


@router.post("/url", status_code=202)
async def ingest_from_url(body: UrlRequest):
    bid = str(parse_uuid(body.business_id, "business_id"))
    await _ensure_business_exists(bid)
    url = await validate_public_url(body.url)
    spawn_task(ingest_url(bid, url))
    return {"status": "processing", "message": f"Ingesting {url}"}


@router.post("/crawl", status_code=202)
async def crawl_website(body: UrlRequest):
    bid = str(parse_uuid(body.business_id, "business_id"))
    await _ensure_business_exists(bid)
    url = await validate_public_url(body.url)
    spawn_task(crawl_site(bid, url))
    return {"status": "processing", "message": f"Crawling {url} — all pages on same domain"}


@router.delete("/documents/{document_id}")
async def delete_document(document_id: str):
    did = str(parse_uuid(document_id, "document_id"))
    status = await execute("DELETE FROM documents WHERE id = $1::uuid", did)
    if is_zero_rows(status):
        raise HTTPException(404, "Document not found")
    return {"status": "deleted"}
