import asyncio
import io
import uuid
from collections import deque
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup

from services.db import get_db, run
from services.embeddings import embed, embed_one

_MAX_PAGES = 50  # max pages to crawl per site
_SKIP_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".mp3"}

_CHUNK_SIZE = 1200   # characters
_CHUNK_OVERLAP = 150


# ── Chunking ──────────────────────────────────────────────────────────────────

def _chunk_text(text: str) -> list[str]:
    """Split text into overlapping chunks."""
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + _CHUNK_SIZE
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start += _CHUNK_SIZE - _CHUNK_OVERLAP
    return chunks


# ── Ingestion ─────────────────────────────────────────────────────────────────

async def ingest_pdf(business_id: str, filename: str, file_bytes: bytes) -> str:
    """Extract text from PDF bytes, chunk, embed, store. Returns document_id."""
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(file_bytes))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    doc_id = await _create_document(business_id, filename, "pdf", None)
    await _process_text(business_id, doc_id, text)
    return doc_id


async def ingest_url(business_id: str, url: str) -> str:
    """Fetch URL, extract visible text, chunk, embed, store. Returns document_id."""
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        response = await client.get(url, headers={"User-Agent": "AriaBot/1.0"})
        response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    text = soup.get_text(separator="\n", strip=True)

    name = soup.title.string.strip() if soup.title else url
    doc_id = await _create_document(business_id, name, "url", url)
    await _process_text(business_id, doc_id, text)
    return doc_id


async def crawl_site(business_id: str, start_url: str) -> str:
    """
    Crawl all pages on the same domain as start_url (BFS, max _MAX_PAGES).
    Combines all page text into a single document.
    Returns document_id.
    """
    base = urlparse(start_url)
    visited: set[str] = set()
    queue: deque[str] = deque([start_url])
    all_text: list[str] = []
    pages_scraped = 0

    doc_id = await _create_document(business_id, f"{base.netloc} (full site)", "url", start_url)

    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        while queue and pages_scraped < _MAX_PAGES:
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            try:
                resp = await client.get(url, headers={"User-Agent": "AriaBot/1.0"})
                if resp.status_code != 200:
                    continue
                if "text/html" not in resp.headers.get("content-type", ""):
                    continue
            except Exception:
                continue

            soup = BeautifulSoup(resp.text, "html.parser")

            # Collect internal links
            for a in soup.find_all("a", href=True):
                href = urljoin(url, a["href"]).split("#")[0].split("?")[0]
                parsed = urlparse(href)
                ext = parsed.path.lower().rsplit(".", 1)[-1] if "." in parsed.path else ""
                if (
                    parsed.netloc == base.netloc
                    and href not in visited
                    and f".{ext}" not in _SKIP_EXTENSIONS
                    and parsed.scheme in ("http", "https")
                ):
                    queue.append(href)

            # Extract text
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            text = soup.get_text(separator="\n", strip=True)
            if text:
                all_text.append(f"[Page: {url}]\n{text}")
                pages_scraped += 1
                print(f"[Crawler] {pages_scraped}/{_MAX_PAGES} — {url}")

    combined = "\n\n---\n\n".join(all_text)
    print(f"[Crawler] done — {pages_scraped} pages, {len(combined)} chars")
    await _process_text(business_id, doc_id, combined)
    return doc_id


async def _create_document(
    business_id: str, name: str, source_type: str, source_url: str | None
) -> str:
    doc_id = str(uuid.uuid4())
    db = get_db()
    await run(lambda: db.table("documents").insert({
        "id": doc_id,
        "business_id": business_id,
        "name": name,
        "source_type": source_type,
        "source_url": source_url,
        "status": "processing",
    }).execute())
    return doc_id


async def _process_text(business_id: str, doc_id: str, text: str) -> None:
    chunks = _chunk_text(text)
    if not chunks:
        await _mark_document(doc_id, "error", 0)
        return

    # Embed in batches of 100
    all_vectors: list[list[float]] = []
    for i in range(0, len(chunks), 100):
        batch = chunks[i : i + 100]
        vectors = await embed(batch)
        all_vectors.extend(vectors)

    db = get_db()
    rows = [
        {
            "document_id": doc_id,
            "business_id": business_id,
            "content": chunk,
            "embedding": vector,
            "chunk_index": idx,
        }
        for idx, (chunk, vector) in enumerate(zip(chunks, all_vectors))
    ]

    # Insert in batches of 100
    for i in range(0, len(rows), 100):
        batch = rows[i : i + 100]
        await run(lambda b=batch: db.table("chunks").insert(b).execute())

    await _mark_document(doc_id, "ready", len(chunks))


async def _mark_document(doc_id: str, status: str, chunk_count: int) -> None:
    db = get_db()
    await run(lambda: db.table("documents").update({
        "status": status,
        "chunk_count": chunk_count,
    }).eq("id", doc_id).execute())


# ── Retrieval ─────────────────────────────────────────────────────────────────

async def retrieve(business_id: str, query: str, top_k: int = 6) -> str:
    """Return the most relevant knowledge base context for a query."""
    query_vector = await embed_one(query)

    db = get_db()
    result = await run(lambda: db.rpc("match_chunks", {
        "query_embedding": query_vector,
        "match_business_id": business_id,
        "match_count": top_k,
        "min_similarity": 0.2,
    }).execute())

    if not result.data:
        return ""

    # Cap at 4000 chars — wide enough to include pricing/model chunks,
    # still small enough to keep Claude fast
    combined = "\n\n---\n\n".join(row["content"] for row in result.data)
    return combined[:4000]
