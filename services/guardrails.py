"""
Abuse / cost guardrails for the public browser demo.

Every demo session and every knowledge ingest calls paid APIs (Deepgram, Claude,
ElevenLabs, OpenAI). A public URL with no limits is an open bill, so this module
enforces, entirely in-memory (single-container deploy):

  - a hard on/off kill-switch          (DEMO_ENABLED=false disables instantly)
  - a cap on concurrent live sessions   (protects against parallel-cost blowups)
  - per-IP daily caps on sessions + ingests
  - global daily caps on sessions + ingests (the spend kill-switch)

Counters reset at UTC midnight and on redeploy. Limits are env-overridable so you
can tighten/loosen from the Railway dashboard without a code change.
"""
from __future__ import annotations

import os
import asyncio
from datetime import datetime, timezone


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# ── Tunable limits (env-overridable) ────────────────────────────────────────
def _enabled() -> bool:            return _bool("DEMO_ENABLED", True)
MAX_CONCURRENT      = _int("DEMO_MAX_CONCURRENT", 4)
IP_DAILY_SESSIONS   = _int("DEMO_IP_DAILY_SESSIONS", 8)
IP_DAILY_INGESTS    = _int("DEMO_IP_DAILY_INGESTS", 5)
GLOBAL_DAILY_SESSIONS = _int("DEMO_GLOBAL_DAILY_SESSIONS", 250)
GLOBAL_DAILY_INGESTS  = _int("DEMO_GLOBAL_DAILY_INGESTS", 120)

# ── State ───────────────────────────────────────────────────────────────────
_lock = asyncio.Lock()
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


def client_ip(headers, fallback: str = "unknown") -> str:
    """Real client IP behind Railway's proxy (X-Forwarded-For: client, proxy, ...)."""
    xff = headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return fallback


async def try_start_session(ip: str) -> tuple[bool, str]:
    """Reserve a live session slot. Returns (ok, human reason)."""
    global _active
    if not _enabled():
        return False, "The live demo is paused right now. Please check back later."
    async with _lock:
        _roll_day()
        if _active >= MAX_CONCURRENT:
            return False, "The demo is busy right now — a few people are talking to Aria. Try again in a minute."
        if _global["sessions"] >= GLOBAL_DAILY_SESSIONS:
            return False, "The demo has hit its limit for today. Please come back tomorrow!"
        if _by_ip.get(ip, {}).get("sessions", 0) >= IP_DAILY_SESSIONS:
            return False, "You've reached today's demo limit from this connection. Try again tomorrow."
        _active += 1
        _global["sessions"] += 1
        _by_ip.setdefault(ip, {}).setdefault("sessions", 0)
        _by_ip[ip]["sessions"] += 1
        return True, "ok"


async def end_session() -> None:
    """Release a live session slot (call in the WS finally block)."""
    global _active
    async with _lock:
        _active = max(0, _active - 1)


async def try_ingest(ip: str) -> tuple[bool, str]:
    """Gate a bring-your-own-knowledge ingest. Returns (ok, human reason)."""
    if not _enabled():
        return False, "The live demo is paused right now. Please check back later."
    async with _lock:
        _roll_day()
        if _global["ingests"] >= GLOBAL_DAILY_INGESTS:
            return False, "The demo has hit its ingest limit for today. Please come back tomorrow!"
        if _by_ip.get(ip, {}).get("ingests", 0) >= IP_DAILY_INGESTS:
            return False, "You've reached today's limit for building knowledge bases from this connection."
        _global["ingests"] += 1
        _by_ip.setdefault(ip, {}).setdefault("ingests", 0)
        _by_ip[ip]["ingests"] += 1
        return True, "ok"


def stats() -> dict:
    return {"active": _active, "day": _day, "global": dict(_global), "unique_ips": len(_by_ip)}
