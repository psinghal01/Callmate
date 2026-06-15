import asyncio
import io
import ipaddress
import re
import socket
import uuid
from collections import deque
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup

from config import settings
from services.db import execute, execute_many, fetch_all, get_http_client, to_pgvector
from services.embeddings import embed, embed_one
from services.llm_client import rewrite_query
from services.md_chunker import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE, chunk_markdown, chunk_text
from services.sarvam_doc_intel import extract_markdown_from_pdf

_MAX_PAGES = 50
_MAX_HTML_BYTES = 5 * 1024 * 1024
_MAX_REDIRECTS = 5
_SKIP_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".mp3"}

_CHUNK_SIZE = DEFAULT_CHUNK_SIZE
_CHUNK_OVERLAP = DEFAULT_CHUNK_OVERLAP
_WEAK_SIMILARITY = 0.35


async def validate_external_url(raw_url: str) -> str:
    """Validate an http(s) URL and block loopback/private/link-local SSRF targets."""
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ValueError("URL must start with http:// or https://")

    hostname = parsed.hostname.lower()
    if hostname in ("localhost", "localhost.localdomain"):
        raise ValueError("Localhost URLs are not allowed")

    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host: {hostname}") from exc

    for info in infos:
        ip_str = info[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise ValueError(f"Invalid resolved IP address for host: {hostname}") from exc
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError("Private or internal network URLs are not allowed")
    return url


async def _fetch_html_safe(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """Fetch HTML with manual redirect validation and a response size cap."""
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        await validate_external_url(current)
        async with client.stream("GET", current, headers={"User-Agent": "CallmateBot/1.0"}) as resp:
            if resp.is_redirect and "location" in resp.headers:
                current = urljoin(current, resp.headers["location"])
                continue
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if "text/html" not in content_type and "text/plain" not in content_type:
                raise ValueError(f"Unsupported content-type: {content_type}")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > _MAX_HTML_BYTES:
                    raise ValueError("Page exceeds maximum allowed size (5 MB)")
                chunks.append(chunk)
            encoding = resp.encoding or "utf-8"
            return current, b"".join(chunks).decode(encoding, errors="replace")
    raise ValueError("Too many redirects")

_GENERAL_GREETING_RE = re.compile(
    r"""
    ^\s*(
        hi+|hello+|hey+|howdy|
        how\s+are\s+you|how\s+r\s+u|what'?s?\s+up|
        good\s+(morning|evening|afternoon|night|day)|
        bye|goodbye|see\s+you|take\s+care|
        thanks?|thank\s+you|thx|ty|
        ok+|okay|sure|cool|got\s+it|great|nice|
        who\s+are\s+you|what\s+are\s+you|
        namaste|namaskar|pranam|
        kaise\s+ho|kya\s+haal|kya\s+chal|sab\s+theek|
        shukriya|dhanyawad|dhanyavaad|
        acha|accha|theek\s+hai|bilkul|haan|nahi|
        alvida|phir\s+milenge|
        vanakkam|romba\s+nandri|nandri|sari|
        namaskaram|dhanyavaadalu|baagunnara|
        nomoshkar|dhonnobad|kemon\s+acho|
        namaskara|dhanyavadagalu|hegiddira
    )\s*[!?.]*\s*$
    """,
    re.VERBOSE | re.IGNORECASE,
)


def is_general_greeting(text: str) -> bool:
    """True when the utterance is a pure greeting/acknowledgement needing no RAG."""
    return bool(_GENERAL_GREETING_RE.match(text))


def _extract_html_text(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


# ── Ingestion ─────────────────────────────────────────────────────────────────

async def ingest_pdf(business_id: str, filename: str, file_bytes: bytes) -> str:
    import pypdf

    doc_id = await _create_document(business_id, filename, "pdf", None)
    try:
        chunks: list[str] = []
        if settings.DOC_INTEL_ENABLED and settings.SARVAM_API_KEY:
            try:
                md = await extract_markdown_from_pdf(file_bytes)
                chunks = chunk_markdown(md, _CHUNK_SIZE, _CHUNK_OVERLAP)
            except Exception as e:
                print(f"[RAG] Sarvam DocIntel fallback to pypdf ({filename}): {e}")

        if not chunks:
            def _read_pdf_sync() -> str:
                reader = pypdf.PdfReader(io.BytesIO(file_bytes))
                return "\n".join(page.extract_text() or "" for page in reader.pages)

            text = await asyncio.to_thread(_read_pdf_sync)
            chunks = chunk_text(text, _CHUNK_SIZE, _CHUNK_OVERLAP)

        await _store_chunks(business_id, doc_id, chunks)
    except Exception as e:
        print(f"[RAG] ingest_pdf error ({filename}): {e}")
        await _safe_mark_error(doc_id)
    return doc_id


async def ingest_url(business_id: str, url: str) -> str:
    doc_id = await _create_document(business_id, url, "url", url)
    try:
        client = get_http_client()
        final_url, html = await _fetch_html_safe(client, url)

        soup = BeautifulSoup(html, "html.parser")
        title = soup.title.string.strip() if soup.title and soup.title.string else final_url
        text = _extract_html_text(soup)

        if title and title != url:
            await execute("UPDATE documents SET name = $1 WHERE id = $2::uuid", title[:200], doc_id)

        await _store_chunks(business_id, doc_id, chunk_text(text, _CHUNK_SIZE, _CHUNK_OVERLAP))
    except Exception as e:
        print(f"[RAG] ingest_url error ({url}): {e}")
        await _safe_mark_error(doc_id)
    return doc_id


async def crawl_site(business_id: str, start_url: str) -> str:
    base = urlparse(start_url)
    visited: set[str] = set()
    queue: deque[str] = deque([start_url])
    all_text: list[str] = []
    pages_scraped = 0

    doc_id = await _create_document(business_id, f"{base.netloc} (full site)", "url", start_url)
    try:
        await validate_external_url(start_url)
        client = get_http_client()
        queued: set[str] = {start_url}
        while queue and pages_scraped < _MAX_PAGES:
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            try:
                final_url, html = await _fetch_html_safe(client, url)
            except Exception as exc:
                print(f"[RAG] crawl skip ({url}): {exc}")
                continue
            visited.add(final_url)

            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True):
                href = urljoin(final_url, a["href"]).split("#")[0].rstrip("/")
                parsed = urlparse(href)
                ext = parsed.path.lower().rsplit(".", 1)[-1] if "." in parsed.path else ""
                if (
                    parsed.netloc.lower() == base.netloc.lower()
                    and not parsed.query
                    and href not in visited
                    and href not in queued
                    and f".{ext}" not in _SKIP_EXTENSIONS
                    and parsed.scheme in ("http", "https")
                ):
                    queued.add(href)
                    queue.append(href)

            text = _extract_html_text(soup)
            if text:
                all_text.append(f"[Page: {final_url}]\n{text}")
                pages_scraped += 1

        combined = "\n\n---\n\n".join(all_text)
        await _store_chunks(business_id, doc_id, chunk_text(combined, _CHUNK_SIZE, _CHUNK_OVERLAP))
    except Exception as e:
        print(f"[RAG] crawl_site error ({start_url}): {e}")
        await _safe_mark_error(doc_id)
    return doc_id


async def _create_document(
    business_id: str, name: str, source_type: str, source_url: str | None
) -> str:
    doc_id = str(uuid.uuid4())
    await execute(
        """
        INSERT INTO documents (id, business_id, name, source_type, source_url, status)
        VALUES ($1::uuid, $2::uuid, $3, $4, $5, 'processing')
        """,
        doc_id,
        business_id,
        name,
        source_type,
        source_url,
    )
    return doc_id


async def _store_chunks(business_id: str, doc_id: str, chunks: list[str]) -> None:
    if not chunks:
        await _mark_document(doc_id, "error", 0)
        return

    all_vectors = await embed(chunks)
    rows = [
        (doc_id, business_id, chunk, to_pgvector(vector), idx)
        for idx, (chunk, vector) in enumerate(zip(chunks, all_vectors))
    ]
    await execute_many(
        """
        INSERT INTO chunks (document_id, business_id, content, embedding, chunk_index)
        VALUES ($1::uuid, $2::uuid, $3, $4::vector, $5)
        """,
        rows,
    )
    await _mark_document(doc_id, "ready", len(chunks))


async def _mark_document(doc_id: str, status: str, chunk_count: int) -> None:
    await execute(
        "UPDATE documents SET status = $1, chunk_count = $2 WHERE id = $3::uuid",
        status,
        chunk_count,
        doc_id,
    )


async def _safe_mark_error(doc_id: str) -> None:
    try:
        await _mark_document(doc_id, "error", 0)
    except Exception as e:
        print(f"[RAG] failed to mark document {doc_id} as error: {e}")


# ── Retrieval ─────────────────────────────────────────────────────────────────

async def _search_chunks(business_id: str, query: str, top_k: int) -> list[dict]:
    query_vector = await embed_one(query)
    return await fetch_all(
        "SELECT content, similarity FROM match_chunks($1::vector, $2::uuid, $3, $4)",
        to_pgvector(query_vector),
        business_id,
        top_k,
        settings.RAG_MIN_SIMILARITY,
    )


async def retrieve(
    business_id: str,
    query: str,
    history: list[dict[str, str]] | None = None,
    top_k: int = 6,
) -> str:
    """Return relevant knowledge base context, with 1-step query rewrite on weak matches."""
    if not query or not query.strip():
        return ""
    rows = await _search_chunks(business_id, query, top_k)
    best_sim = max((r.get("similarity", 0.0) for r in rows), default=0.0)

    if (not rows or best_sim < _WEAK_SIMILARITY) and history:
        rewritten = await rewrite_query(query, history)
        if rewritten.lower() != query.strip().lower():
            retry_rows = await _search_chunks(business_id, rewritten, top_k)
            retry_sim = max((r.get("similarity", 0.0) for r in retry_rows), default=0.0)
            if retry_sim > best_sim:
                rows = retry_rows

    if not rows:
        return ""

    combined = "\n\n---\n\n".join(row["content"] for row in rows)
    return combined[: settings.RAG_MAX_CONTEXT_CHARS]
