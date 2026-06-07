import httpx
from config import settings

_URL = "https://api.openai.com/v1/embeddings"
_MODEL = "text-embedding-3-small"
_DIMS = 1024  # matches pgvector schema dimension


async def embed(texts: list[str]) -> list[list[float]]:
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            _URL,
            headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
            json={"input": texts, "model": _MODEL, "dimensions": _DIMS},
        )
        response.raise_for_status()
        data = response.json()
        return [item["embedding"] for item in data["data"]]


async def embed_one(text: str) -> list[float]:
    results = await embed([text])
    return results[0]
