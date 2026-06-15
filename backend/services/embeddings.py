import asyncio
import math
from huggingface_hub import AsyncInferenceClient
from config import settings
from services.db import LoopBound, safe_close

_DIMS = 1024  # intfloat/multilingual-e5-large — matches pgvector schema dimension
_BATCH_SIZE = 32
_EMBED_TIMEOUT = 30.0
_semaphore: LoopBound[asyncio.Semaphore] = LoopBound(lambda: asyncio.Semaphore(5))

_client: AsyncInferenceClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def _get_client() -> AsyncInferenceClient:
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client_loop is not loop:
        if not settings.HF_TOKEN:
            raise RuntimeError("HF_TOKEN is not configured")
        _client = AsyncInferenceClient(token=settings.HF_TOKEN, timeout=_EMBED_TIMEOUT)
        _client_loop = loop
    return _client


async def close_client() -> None:
    global _client, _client_loop
    await safe_close(_client)
    _client = None
    _client_loop = None


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]


async def _embed_batch(texts: list[str]) -> list[list[float]]:
    client = _get_client()
    async with _semaphore.get():
        raw = await asyncio.wait_for(
            client.feature_extraction(texts, model=settings.EMBEDDING_MODEL),
            timeout=_EMBED_TIMEOUT,
        )

    vectors = raw.tolist() if hasattr(raw, "tolist") else raw
    if vectors and isinstance(vectors[0], (int, float)):
        vectors = [vectors]
    # Handle 3D token-level outputs [batch, seq_len, dims] by mean-pooling tokens
    if vectors and isinstance(vectors[0], list) and vectors[0] and isinstance(vectors[0][0], list):
        pooled: list[list[float]] = []
        for token_matrix in vectors:
            n_tok = len(token_matrix)
            if n_tok == 0:
                pooled.append([])
            else:
                dims = len(token_matrix[0])
                pooled.append([sum(tok[d] for tok in token_matrix) / n_tok for d in range(dims)])
        vectors = pooled

    if not vectors or len(vectors) != len(texts) or any(len(v) != _DIMS for v in vectors):
        bad = next((len(v) for v in (vectors or []) if len(v) != _DIMS), 0)
        raise ValueError(f"Expected {len(texts)} x {_DIMS}-dim embeddings, got len={len(vectors or [])}, dim={bad}")

    return [_l2_normalize([float(v) for v in row]) for row in vectors]


async def embed(texts: list[str]) -> list[list[float]]:
    """Embed document passages with E5 'passage:' prefix."""
    if not texts:
        return []
    prefixed = [f"passage: {t}" for t in texts]
    batches = [prefixed[i : i + _BATCH_SIZE] for i in range(0, len(prefixed), _BATCH_SIZE)]
    results = await asyncio.gather(*(_embed_batch(b) for b in batches))
    return [vec for batch in results for vec in batch]


async def embed_one(text: str) -> list[float]:
    """Embed a search query with E5 'query:' prefix."""
    if not text.strip():
        raise ValueError("Query text cannot be empty")
    results = await _embed_batch([f"query: {text}"])
    return results[0]
