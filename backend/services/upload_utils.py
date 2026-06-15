"""Shared upload and URL validation helpers for knowledge routers."""

from __future__ import annotations

from fastapi import HTTPException, UploadFile
from services.rag import validate_external_url

_CHUNK_READ_BYTES = 256 * 1024


async def read_pdf_upload(file: UploadFile, max_bytes: int, limit_label: str) -> bytes:
    """Validate filename, magic bytes, and size in streaming chunks."""
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_CHUNK_READ_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(400, f"File too large — max {limit_label}")
        chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise HTTPException(400, "Uploaded PDF is empty")
    if not data.lstrip().startswith(b"%PDF-"):
        raise HTTPException(400, "File does not appear to be a valid PDF")
    return data


async def validate_public_url(raw_url: str) -> str:
    """Validate external http(s) URL and reject SSRF targets with HTTP 400."""
    try:
        return await validate_external_url(raw_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
