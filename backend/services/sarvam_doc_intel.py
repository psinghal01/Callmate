"""Async wrapper around Sarvam Document Intelligence (PDF -> Markdown)."""

from __future__ import annotations

import asyncio
import io
import os
import tempfile
import zipfile

from sarvamai import SarvamAI
from config import settings


_MAX_MD_UNCOMPRESSED_BYTES = 25 * 1024 * 1024


def _run_job_sync(pdf_bytes: bytes, language: str = "en-IN", timeout_seconds: float = 120.0) -> bytes:
    if not settings.SARVAM_API_KEY:
        raise RuntimeError("SARVAM_API_KEY is not configured")

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as pdf_tmp:
        pdf_tmp.write(pdf_bytes)
        pdf_path = pdf_tmp.name

    zip_path: str | None = None
    try:
        client = SarvamAI(api_subscription_key=settings.SARVAM_API_KEY)
        job = client.document_intelligence.create_job(
            language=language,
            output_format="md",
        )
        job.upload_file(pdf_path)
        job.start()
        try:
            status = job.wait_until_complete(timeout=timeout_seconds)
        except TypeError:
            status = job.wait_until_complete()

        if status.job_state == "Failed":
            raise RuntimeError("Sarvam Document Intelligence job failed")

        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as zip_tmp:
            zip_path = zip_tmp.name

        job.download_output(zip_path)
        with open(zip_path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)
        if zip_path and os.path.exists(zip_path):
            os.remove(zip_path)


def _extract_markdown(zip_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        md_files = sorted(name for name in zf.namelist() if name.endswith(".md"))
        if not md_files:
            raise ValueError("Sarvam Document Intelligence returned no .md files")
        total_size = sum(zf.getinfo(name).file_size for name in md_files)
        if total_size > _MAX_MD_UNCOMPRESSED_BYTES:
            raise ValueError("Extracted Markdown exceeds size limit")
        parts = [zf.read(name).decode("utf-8", errors="replace") for name in md_files]
    return "\n\n".join(parts)


async def extract_markdown_from_pdf(
    pdf_bytes: bytes,
    language: str = "en-IN",
    timeout_seconds: float = 120.0,
) -> str:
    """Convert PDF bytes to structured Markdown via Sarvam Document Intelligence."""
    zip_bytes = await asyncio.wait_for(
        asyncio.to_thread(_run_job_sync, pdf_bytes, language, timeout_seconds),
        timeout=timeout_seconds + 5.0,
    )
    return _extract_markdown(zip_bytes)
