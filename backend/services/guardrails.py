"""
Abuse / cost guardrails for the public browser demo.

Every demo session and every knowledge ingest calls paid APIs (Sarvam ASR/TTS/LLM,
Groq, HuggingFace). A public URL with no limits is an open bill, so this module
enforces, entirely in-memory (single-container deploy):

  - a hard on/off kill-switch          (DEMO_ENABLED=false disables instantly)
  - a cap on concurrent live sessions   (protects against parallel-cost blowups)
  - per-IP daily caps on sessions + ingests
  - global daily caps on sessions + ingests (the spend kill-switch)

Counters reset at UTC midnight and on redeploy. Limits are configured via
`config.settings` (from `.env` or environment variables).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Mapping

from config import settings
from services.db import LoopBound

# ── State ───────────────────────────────────────────────────────────────────
_MAX_TRACKED_IPS = 10_000
_lock: LoopBound[asyncio.Lock] = LoopBound(asyncio.Lock)
_active = 0
_day: str = ""
_global = {"sessions": 0, "ingests": 0}
_by_ip: dict[str, dict[str, int]] = {}


def _roll_day() -> None:
    """Reset all daily counters when the UTC date changes."""
    global _day, _global, _by_ip
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if today != _day:
        _day = today
        _global = {"sessions": 0, "ingests": 0}
        _by_ip = {}


def client_ip(headers: Mapping[str, str], fallback: str = "unknown") -> str:
    """Resolve client IP, trusting X-Forwarded-For only when configured."""
    if settings.TRUST_PROXY_HEADERS:
        xff = headers.get("x-forwarded-for")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
    return fallback or "unknown"


def _record_ip_usage(ip: str, bucket: str) -> None:
    if ip not in _by_ip and len(_by_ip) >= _MAX_TRACKED_IPS:
        _by_ip.pop(next(iter(_by_ip)))
    entry = _by_ip.setdefault(ip, {})
    entry[bucket] = entry.get(bucket, 0) + 1


async def _try_consume(
    ip: str,
    bucket: str,
    global_cap: int,
    ip_cap: int,
    global_msg: str,
    ip_msg: str,
    require_slot: bool = False,
) -> tuple[bool, str]:
    global _active
    if not settings.DEMO_ENABLED:
        return False, "The live demo is paused right now. Please check back later."
    async with _lock.get():
        _roll_day()
        if require_slot and _active >= settings.DEMO_MAX_CONCURRENT:
            return False, "The demo is busy right now — a few people are talking to Mate. Try again in a minute."
        if _global[bucket] >= global_cap:
            return False, global_msg
        if _by_ip.get(ip, {}).get(bucket, 0) >= ip_cap:
            return False, ip_msg
        if require_slot:
            _active += 1
        _global[bucket] += 1
        _record_ip_usage(ip, bucket)
        return True, "ok"


async def try_start_session(ip: str) -> tuple[bool, str]:
    """Reserve a live session slot. Returns (ok, human reason)."""
    return await _try_consume(
        ip=ip,
        bucket="sessions",
        global_cap=settings.DEMO_GLOBAL_DAILY_SESSIONS,
        ip_cap=settings.DEMO_IP_DAILY_SESSIONS,
        global_msg="The demo has hit its limit for today. Please come back tomorrow!",
        ip_msg="You've reached today's demo limit from this connection. Try again tomorrow.",
        require_slot=True,
    )


async def end_session() -> None:
    """Release a live session slot (call in the WS finally block)."""
    global _active
    async with _lock.get():
        _active = max(0, _active - 1)


async def try_ingest(ip: str) -> tuple[bool, str]:
    """Gate a bring-your-own-knowledge ingest. Returns (ok, human reason)."""
    return await _try_consume(
        ip=ip,
        bucket="ingests",
        global_cap=settings.DEMO_GLOBAL_DAILY_INGESTS,
        ip_cap=settings.DEMO_IP_DAILY_INGESTS,
        global_msg="The demo has hit its ingest limit for today. Please come back tomorrow!",
        ip_msg="You've reached today's limit for building knowledge bases from this connection.",
    )
