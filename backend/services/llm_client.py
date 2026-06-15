import asyncio
from typing import Awaitable, Callable
from openai import AsyncOpenAI
from config import settings
from services.db import safe_close

_client: AsyncOpenAI | None = None
_client_loop: asyncio.AbstractEventLoop | None = None
_fallback_client: AsyncOpenAI | None = None
_fallback_loop: asyncio.AbstractEventLoop | None = None
_MAX_HISTORY_TURNS = 8
_LLM_TIMEOUT_SECONDS = 25.0


def _get_client() -> AsyncOpenAI:
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client_loop is not loop:
        if not settings.SARVAM_API_KEY:
            raise RuntimeError("SARVAM_API_KEY is not configured")
        _client = AsyncOpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.SARVAM_API_KEY,
            timeout=_LLM_TIMEOUT_SECONDS,
        )
        _client_loop = loop
    return _client


def _get_fallback_client() -> AsyncOpenAI | None:
    global _fallback_client, _fallback_loop
    if not settings.GROQ_API_KEY:
        return None
    loop = asyncio.get_running_loop()
    if _fallback_client is None or _fallback_loop is not loop:
        _fallback_client = AsyncOpenAI(
            base_url=settings.FALLBACK_LLM_BASE_URL,
            api_key=settings.GROQ_API_KEY,
            timeout=_LLM_TIMEOUT_SECONDS,
        )
        _fallback_loop = loop
    return _fallback_client


async def close_clients() -> None:
    """Close shared OpenAI-compatible HTTP clients on shutdown."""
    global _client, _client_loop, _fallback_client, _fallback_loop
    for client in (_client, _fallback_client):
        await safe_close(client)
    _client = None
    _client_loop = None
    _fallback_client = None
    _fallback_loop = None


async def complete_with_fallback(
    messages: list[dict[str, str]],
    max_tokens: int = 120,
    temperature: float = 0.0,
) -> str | None:
    """Run a non-streaming chat completion with Sarvam -> Groq fallback."""
    for client_fn, model in (
        (_get_client, settings.LLM_MODEL),
        (_get_fallback_client, settings.FALLBACK_LLM_MODEL),
    ):
        try:
            client = client_fn()
            if not client:
                continue
            resp = await client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            if content:
                return content
        except Exception as exc:
            print(f"[LLM] {model} completion failed: {exc}")
            continue
    return None


async def _stream_once(
    client: AsyncOpenAI,
    model: str,
    messages: list[dict[str, str]],
    on_text: Callable[[str], Awaitable[None]],
    cancel_event: asyncio.Event | None,
) -> str:
    full = ""
    stream = await client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=200,
        stream=True,
    )
    try:
        async for chunk in stream:
            if cancel_event and cancel_event.is_set():
                break
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                full += delta
                await on_text(delta)
    finally:
        await safe_close(stream)
    return full


async def stream_response(
    system: str,
    history: list[dict[str, str]],
    on_text: Callable[[str], Awaitable[None]],
    cancel_event: asyncio.Event | None = None,
) -> str:
    """
    Stream primary Sarvam LLM tokens into on_text(), failing over to Groq
    only if the primary provider errors before emitting any output.
    """
    trimmed = history[-(_MAX_HISTORY_TURNS * 2) :]
    messages = [{"role": "system", "content": system}, *trimmed]
    emitted = False

    async def _tracked_on_text(delta: str) -> None:
        nonlocal emitted
        emitted = True
        await on_text(delta)

    try:
        return await _stream_once(
            _get_client(), settings.LLM_MODEL, messages, _tracked_on_text, cancel_event
        )
    except Exception as primary_err:
        if (cancel_event and cancel_event.is_set()) or emitted:
            raise
        fallback = _get_fallback_client()
        if not fallback:
            raise
        print(f"[LLM] Primary failed ({primary_err}); failing over to {settings.FALLBACK_LLM_MODEL}")
        return await _stream_once(
            fallback, settings.FALLBACK_LLM_MODEL, messages, on_text, cancel_event
        )


async def rewrite_query(query: str, history: list[dict[str, str]]) -> str:
    """Rewrite a follow-up or ambiguous query into a standalone search query."""
    if not query.strip():
        return query

    recent = history[-4:]
    context = "\n".join(f"{m['role']}: {m['content']}" for m in recent)
    prompt = (
        "Rewrite the user's latest question into a concise standalone search query "
        "for a business knowledge base. Resolve pronouns using the conversation context. "
        "Return ONLY the rewritten query, nothing else.\n\n"
        f"Conversation:\n{context}\n\nLatest question: {query}"
    )
    rewritten = await complete_with_fallback(
        [{"role": "user", "content": prompt}],
        max_tokens=60,
        temperature=0.0,
    )
    return rewritten or query
