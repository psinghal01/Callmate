import anthropic
from config import settings

_client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)


async def get_response(system: str, history: list) -> str:
    """
    Get a complete Claude response.
    System prompt is marked for caching — Anthropic stores it server-side
    for 5 minutes so repeated turns skip re-processing it (saves ~40% latency).
    """
    async with _client.messages.stream(
        model="claude-haiku-4-5-20251001",
        max_tokens=100,
        system=[{
            "type": "text",
            "text": system,
            "cache_control": {"type": "ephemeral"},
        }],
        messages=history,
        extra_headers={"anthropic-beta": "prompt-caching-2024-07-31"},
    ) as stream:
        return await stream.get_final_text()
