from __future__ import annotations

import asyncio
import base64
from typing import Any, AsyncGenerator

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse
from config import settings
from services.db import safe_close
from services.language import LANGUAGE_MAP

TTS_MODEL = "bulbul:v3"
SUPPORTED_LANGS = set(LANGUAGE_MAP.keys())
FALLBACK_LANG = "en-IN"

_SPEAKER_MAP: dict[str, str] = {
    "hi-IN": "shubh",
    "mr-IN": "shubh",
    "gu-IN": "shubh",
    "bn-IN": "shubh",
    "ta-IN": "arya",
    "te-IN": "arya",
    "kn-IN": "arya",
    "en-IN": "arya",
}
_DEFAULT_SPEAKER = "arya"


async def synthesize_stream(
    text: str,
    language_code: str,
    cancel_event: asyncio.Event | None = None,
    output_audio_codec: str = "mp3",
    speech_sample_rate: int | None = None,
) -> AsyncGenerator[bytes, None]:
    """Stream audio chunks from Sarvam Bulbul v3, aborting on cancel_event."""
    if not text or not text.strip():
        return
    if not settings.SARVAM_API_KEY:
        raise RuntimeError("SARVAM_API_KEY is not configured")

    lang = language_code if language_code in SUPPORTED_LANGS else FALLBACK_LANG
    speaker = _SPEAKER_MAP.get(lang, _DEFAULT_SPEAKER)
    client = AsyncSarvamAI(api_subscription_key=settings.SARVAM_API_KEY)

    cfg: dict[str, Any] = {
        "target_language_code": lang,
        "speaker": speaker,
        "output_audio_codec": output_audio_codec,
        "min_buffer_size": 50,
        "max_chunk_length": 200,
    }
    if speech_sample_rate is not None:
        cfg["speech_sample_rate"] = speech_sample_rate

    try:
        async with client.text_to_speech_streaming.connect(
            model=TTS_MODEL,
            send_completion_event=True,
        ) as tts_ws:
            await tts_ws.configure(**cfg)
            await tts_ws.convert(text)
            await tts_ws.flush()

            async for message in tts_ws:
                if cancel_event and cancel_event.is_set():
                    return
                if isinstance(message, AudioOutput):
                    yield base64.b64decode(message.data.audio)
                elif isinstance(message, EventResponse) and message.data.event_type == "final":
                    return
    except Exception as exc:
        if not (cancel_event and cancel_event.is_set()):
            raise RuntimeError(f"Sarvam TTS error: {exc}") from exc
    finally:
        await safe_close(client)
