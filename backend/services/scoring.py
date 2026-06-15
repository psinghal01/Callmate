"""Post-call weighted lead scoring (hot / warm / cold)."""

from __future__ import annotations

import re

from services.db import execute
from services.llm_client import complete_with_fallback

_INTENT_PHRASES = (
    "interested", "tell me more", "how do i", "sounds good", "sign me up",
    "book", "schedule", "appointment", "price", "cost", "quote",
    "haan", "bilkul", "zaroor", "batao", "chahiye", "theek hai",
    "हाँ", "बिल्कुल", "ज़रूर", "बताओ", "चाहिए", "बुक", "कीमत", "ठीक है",
)
_NETWORK_PHRASES = (
    "team", "company", "colleagues", "friends", "family", "clients",
    "referral", "dost", "parichit",
    "टीम", "कंपनी", "दोस्त", "परिवार", "क्लाइंट",
)
_INTENT_RE = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(p) for p in _INTENT_PHRASES) + r")(?!\w)")
_NETWORK_RE = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(p) for p in _NETWORK_PHRASES) + r")(?!\w)")


async def _score_tone(transcript: str) -> int:
    """Return 0 (disengaged), 1 (neutral), or 2 (enthusiastic)."""
    if not transcript.strip():
        return 1
    prompt = (
        "Rate the caller's engagement/tone in this call transcript as a single digit:\n"
        "0 = negative/disengaged, 1 = neutral, 2 = interested/enthusiastic.\n"
        "Return ONLY 0, 1, or 2.\n\n"
        f"{transcript[:1500]}"
    )
    raw = await complete_with_fallback(
        [{"role": "user", "content": prompt}],
        max_tokens=5,
        temperature=0.0,
    )
    if raw:
        for ch in raw:
            if ch in ("0", "1", "2"):
                return int(ch)
    return 1


async def score_conversation(
    conversation_id: str,
    history: list[dict[str, str]],
    duration_seconds: int,
    escalated: bool = False,
) -> dict[str, int | str]:
    """Compute weighted lead score (0-100) and persist to conversations."""
    user_text = " ".join(
        m.get("content", "") for m in history if m.get("role") == "user" and m.get("content")
    )
    lower = user_text.lower()

    intent_pts = 40 if _INTENT_RE.search(lower) else 0
    duration_pts = 0 if duration_seconds < 30 else (10 if duration_seconds <= 90 else 25)
    network_pts = 15 if _NETWORK_RE.search(lower) else 0
    tone_pts = (await _score_tone(user_text)) * 10
    escalation_penalty = -15 if escalated else 0

    total = max(0, min(100, intent_pts + duration_pts + network_pts + tone_pts + escalation_penalty))
    tier = "hot" if total >= 70 else ("warm" if total >= 35 else "cold")

    await execute(
        "UPDATE conversations SET lead_score = $1, lead_tier = $2 WHERE id = $3::uuid",
        total,
        tier,
        conversation_id,
    )
    return {"lead_score": total, "lead_tier": tier}
