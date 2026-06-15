from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from enum import Enum, auto
from typing import Awaitable, Callable

from sarvamai import AsyncSarvamAI
from config import settings
from services.db import safe_close
from services.language import detect_language

ASR_MODEL = "saaras:v3"
ASR_SAMPLE_RATE = 16000
ASR_MODE = "transcribe"
ASR_CODEC = "pcm_s16le"


class ASREventType(Enum):
    SPEECH_START = auto()
    SPEECH_END = auto()
    TRANSCRIPT = auto()


@dataclass
class ASREvent:
    type: ASREventType
    transcript: str = ""
    language_code: str = "en-IN"


class SarvamASRSession:
    """Manages a Sarvam Saaras v3 streaming ASR WebSocket session."""

    def __init__(self, sample_rate: int = ASR_SAMPLE_RATE):
        if not settings.SARVAM_API_KEY:
            raise RuntimeError("SARVAM_API_KEY is not configured")
        self._sample_rate = sample_rate

    async def run(
        self,
        audio_queue: asyncio.Queue[bytes | None],
        event_callback: Callable[[ASREvent], Awaitable[None]],
    ) -> None:
        client = AsyncSarvamAI(api_subscription_key=settings.SARVAM_API_KEY)

        async with client.speech_to_text_streaming.connect(
            model=ASR_MODEL,
            mode=ASR_MODE,
            language_code=settings.ASR_DEFAULT_LANGUAGE,
            sample_rate=self._sample_rate,
            input_audio_codec=ASR_CODEC,
            high_vad_sensitivity=True,
            vad_signals=True,
        ) as asr_ws:
            send_task = asyncio.create_task(self._send_loop(asr_ws, audio_queue, self._sample_rate))
            recv_task = asyncio.create_task(self._recv_loop(asr_ws, event_callback))

            try:
                done, pending = await asyncio.wait(
                    [send_task, recv_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                # When send_task finishes (after flush), give recv_task a brief window
                # to deliver any final flushed transcript before cancelling it.
                if send_task in done and recv_task in pending:
                    try:
                        await asyncio.wait_for(asyncio.shield(recv_task), timeout=1.0)
                    except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                        pass
                for task in (send_task, recv_task):
                    if not task.done():
                        task.cancel()
                        try:
                            await task
                        except (asyncio.CancelledError, Exception):
                            pass
                for task in done:
                    if not task.cancelled():
                        exc = task.exception()
                        if exc is not None:
                            raise exc
            finally:
                for task in (send_task, recv_task):
                    if not task.done():
                        task.cancel()
                        try:
                            await task
                        except (asyncio.CancelledError, Exception):
                            pass
                await safe_close(client)

    @staticmethod
    async def _send_loop(
        asr_ws,
        audio_queue: asyncio.Queue[bytes | None],
        sample_rate: int,
    ) -> None:
        while True:
            chunk = await audio_queue.get()
            if chunk is None:
                try:
                    await asr_ws.flush()
                except Exception:
                    pass
                break

            encoded = base64.b64encode(chunk).decode("utf-8")
            await asr_ws.transcribe(
                audio=encoded,
                encoding="audio/pcm",
                sample_rate=sample_rate,
            )

    @staticmethod
    async def _recv_loop(
        asr_ws,
        event_callback: Callable[[ASREvent], Awaitable[None]],
    ) -> None:
        async for message in asr_ws:
            msg_type = getattr(message, "type", None)
            msg_data = getattr(message, "data", None)
            signal_type = getattr(msg_data, "signal_type", None)

            if msg_type == "events" and signal_type == "START_SPEECH":
                await event_callback(ASREvent(type=ASREventType.SPEECH_START))
            elif msg_type == "events" and signal_type == "END_SPEECH":
                await event_callback(ASREvent(type=ASREventType.SPEECH_END))
            elif msg_type == "data":
                raw_text = getattr(msg_data, "transcript", "")
                text = raw_text.strip() if isinstance(raw_text, str) else ""
                if not text:
                    continue
                await event_callback(
                    ASREvent(
                        type=ASREventType.TRANSCRIPT,
                        transcript=text,
                        language_code=detect_language(text),
                    )
                )
