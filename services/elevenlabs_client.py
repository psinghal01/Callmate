import asyncio
import base64
import json
import websockets
from config import settings

_MODEL = "eleven_flash_v2_5"
_FORMAT = "ulaw_8000"  # phone default; browser uses "pcm_16000"

_VOICE_SETTINGS = {
    "stability": 0.55,
    "similarity_boost": 0.85,
    "style": 0.05,
    "use_speaker_boost": True,
}

# Chars buffered before EL triggers generation. Low first value = fast first audio.
_CHUNK_SCHEDULE = [50, 120, 200, 260]


def _ws_url(output_format: str) -> str:
    return (
        f"wss://api.elevenlabs.io/v1/text-to-speech/{settings.ELEVENLABS_VOICE_ID}/stream-input"
        f"?model_id={_MODEL}&output_format={output_format}&inactivity_timeout=20"
    )


class ElevenLabsStream:
    """
    Streaming TTS over ElevenLabs WebSocket. Text is pushed in as Claude
    generates it; audio streams back continuously (no per-sentence gaps).
    """

    def __init__(self, on_audio_chunk, output_format: str = _FORMAT):
        self._on_audio = on_audio_chunk
        self._output_format = output_format
        self._ws = None
        self._recv_task = None
        self._done = asyncio.Event()

    async def start(self) -> None:
        headers = {"xi-api-key": settings.ELEVENLABS_API_KEY}
        self._ws = await websockets.connect(
            _ws_url(self._output_format), additional_headers=headers, max_size=None
        )
        # BOS — must be first message
        await self._ws.send(json.dumps({
            "text": " ",
            "voice_settings": _VOICE_SETTINGS,
            "generation_config": {"chunk_length_schedule": _CHUNK_SCHEDULE},
        }))
        self._recv_task = asyncio.create_task(self._recv())

    async def send(self, text: str) -> None:
        if self._ws and text:
            try:
                await self._ws.send(json.dumps({"text": text, "try_trigger_generation": True}))
            except Exception:
                pass

    async def finish(self) -> None:
        """Flush remaining text and wait for all audio to arrive."""
        if self._ws:
            try:
                await self._ws.send(json.dumps({"text": ""}))
            except Exception:
                pass
        try:
            await asyncio.wait_for(self._done.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass

    async def close(self) -> None:
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._recv_task:
            self._recv_task.cancel()
            try:
                await self._recv_task
            except (asyncio.CancelledError, Exception):
                pass

    async def _recv(self) -> None:
        try:
            async for raw in self._ws:
                data = json.loads(raw)
                audio_b64 = data.get("audio")
                if audio_b64:
                    await self._on_audio(base64.b64decode(audio_b64))
                if data.get("isFinal"):
                    self._done.set()
                    break
        except (websockets.ConnectionClosed, asyncio.CancelledError):
            self._done.set()
        except Exception as e:
            print(f"[EL-WS] {e}")
            self._done.set()


# ── HTTP fallback (used for the greeting — a single fixed phrase) ──────────────

import httpx

_HTTP_BASE = "https://api.elevenlabs.io/v1/text-to-speech"


async def speak_http(text: str, on_audio_chunk) -> None:
    url = f"{_HTTP_BASE}/{settings.ELEVENLABS_VOICE_ID}/stream?output_format={_FORMAT}&optimize_streaming_latency=4"
    headers = {"xi-api-key": settings.ELEVENLABS_API_KEY, "Content-Type": "application/json"}
    payload = {"text": text, "model_id": _MODEL, "voice_settings": _VOICE_SETTINGS}

    async with httpx.AsyncClient(timeout=30) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            if response.status_code != 200:
                body = await response.aread()
                print(f"[EL] error {response.status_code}: {body[:200]}")
                return
            async for chunk in response.aiter_bytes(chunk_size=2048):
                if chunk:
                    await on_audio_chunk(chunk)


class ElevenLabsClient:
    """HTTP one-shot — used for fixed phrases like the greeting."""
    def __init__(self, on_audio_chunk):
        self._on_audio_chunk = on_audio_chunk

    async def connect(self): pass
    async def close(self): pass

    async def speak(self, text: str) -> None:
        await speak_http(text, self._on_audio_chunk)
