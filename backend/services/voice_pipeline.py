"""Shared voice pipeline helpers for demo_stream and twilio_stream."""

from __future__ import annotations

import asyncio
from prompts.system_prompt import build as build_system_prompt
from services.db import fetch_val
from services.llm_client import stream_response
from services.rag import is_general_greeting, retrieve


async def has_ready_knowledge(business_id: str | None) -> bool:
    """Return True when the business has at least one ready knowledge document."""
    if not business_id:
        return False
    ready_count = await fetch_val(
        "SELECT COUNT(*) FROM documents WHERE business_id = $1::uuid AND status = 'ready'",
        business_id,
    )
    return bool(ready_count and ready_count > 0)


async def retrieve_turn_knowledge(
    business_id: str | None,
    has_knowledge: bool,
    transcript: str,
    history: list[dict[str, str]],
    cached_knowledge: str,
) -> tuple[str, str]:
    """Retrieve turn RAG context, falling back to cached_knowledge on empty/greeting turns."""
    if not has_knowledge or not business_id:
        return "", cached_knowledge
    if is_general_greeting(transcript):
        return cached_knowledge, cached_knowledge
    try:
        knowledge = await retrieve(business_id, transcript, history=history)
        return knowledge, (knowledge or cached_knowledge)
    except Exception as exc:
        print(f"[RAG] ERROR: {exc}")
        return "", cached_knowledge


async def generate_turn_reply(
    business: dict,
    history: list[dict[str, str]],
    knowledge: str,
    cancel_event: asyncio.Event,
) -> str:
    """Build the business system prompt and generate the assistant's reply."""
    system = build_system_prompt(
        business_name=business.get("name") or "",
        persona_name=business.get("persona_name") or "Mate",
        tone=business.get("tone") or "warm, professional",
        knowledge=knowledge,
    )

    async def _noop(_: str) -> None:
        return None

    return await stream_response(
        system=system,
        history=history,
        on_text=_noop,
        cancel_event=cancel_event,
    )


async def cancel_turn_and_reset(
    turn_task: asyncio.Task | None,
    cancel_event: asyncio.Event,
) -> asyncio.Event:
    """Signal cancellation, await the in-flight turn task, and return a fresh Event."""
    cancel_event.set()
    if turn_task and not turn_task.done():
        turn_task.cancel()
        try:
            await turn_task
        except (asyncio.CancelledError, Exception):
            pass
    return asyncio.Event()


async def shutdown_stream(
    cancel_event: asyncio.Event,
    turn_task: asyncio.Task | None,
    audio_queue: asyncio.Queue[bytes | None],
    asr_task: asyncio.Task | None,
) -> None:
    """Cancel active turn and cleanly stop the ASR task."""
    cancel_event.set()
    if turn_task and not turn_task.done():
        turn_task.cancel()
        try:
            await turn_task
        except (asyncio.CancelledError, Exception):
            pass

    try:
        audio_queue.put_nowait(None)
    except asyncio.QueueFull:
        try:
            audio_queue.get_nowait()
            audio_queue.put_nowait(None)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass

    if asr_task:
        try:
            await asyncio.wait_for(asr_task, timeout=2.0)
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            asr_task.cancel()
