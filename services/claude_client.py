import anthropic
from typing import Callable, Awaitable
from config import settings

_client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

_MAX_HISTORY_TURNS = 8  # keep last 8 turns — older context degrades TTFT


async def stream_response(
    system: str,
    history: list,
    on_text: Callable[[str], Awaitable[None]],
) -> str:
    """
    Stream Claude's response token-by-token into on_text() as it generates.
    Lets TTS start speaking the first words before the full reply exists.
    Returns the complete response for history logging.
    """
    trimmed = history[-(_MAX_HISTORY_TURNS * 2):]
    full = ""

    async with _client.messages.stream(
        model="claude-haiku-4-5-20251001",
        max_tokens=120,
        system=[{
            "type": "text",
            "text": system,
            "cache_control": {"type": "ephemeral"},
        }],
        messages=trimmed,
        extra_headers={"anthropic-beta": "prompt-caching-2024-07-31"},
    ) as stream:
        async for token in stream.text_stream:
            full += token
            await on_text(token)

    return full
