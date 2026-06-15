"""Zero-latency background LLM-as-Judge for RAG retrieval and groundedness."""

from __future__ import annotations

import json
from typing import Any

from config import settings
from services.db import execute
from services.llm_client import complete_with_fallback


def _clamp_score(value: Any) -> int:
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return 3


def _parse_judge_json(raw: str) -> dict[str, Any]:
    start = raw.find("{")
    if start == -1:
        raise ValueError("No JSON object in eval output")
    obj, _ = json.JSONDecoder().raw_decode(raw, start)
    if not isinstance(obj, dict):
        raise ValueError("Eval output JSON must be an object")
    return obj


async def fire_eval(
    business_id: str,
    query: str,
    knowledge: str,
    response: str,
    conversation_id: str | None = None,
) -> None:
    """Score retrieval relevance and response groundedness in the background."""
    if not settings.EVALS_ENABLED or (not settings.SARVAM_API_KEY and not settings.GROQ_API_KEY):
        return
    if not business_id or not knowledge.strip() or not response.strip():
        return

    prompt = (
        "Score this voice assistant RAG turn on a 1-5 scale (1=poor, 5=excellent).\n"
        "Return ONLY JSON: "
        '{"relevance_score": int, "groundedness_score": int, "reason": "short reason"}\n\n'
        f"User Query: {query}\n\n"
        f"Retrieved Knowledge:\n{knowledge[:2000]}\n\n"
        f"Assistant Response: {response}"
    )

    try:
        raw = await complete_with_fallback(
            [{"role": "user", "content": prompt}],
            max_tokens=120,
            temperature=0.0,
        )
        if not raw:
            return
        parsed = _parse_judge_json(raw)

        await execute(
            """
            INSERT INTO evals (business_id, conversation_id, query, relevance_score, groundedness_score, reason)
            VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6)
            """,
            business_id,
            conversation_id,
            query[:500],
            _clamp_score(parsed.get("relevance_score")),
            _clamp_score(parsed.get("groundedness_score")),
            str(parsed.get("reason", ""))[:300],
        )
    except Exception as e:
        print(f"[Eval] background eval skipped: {e}")
