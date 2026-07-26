import asyncio
import json
import websockets
from typing import Callable, Awaitable, Optional
from config import settings

def _build_url(encoding: str, sample_rate: int) -> str:
    return (
        "wss://api.deepgram.com/v1/listen"
        "?model=nova-3"
        "&language=en"
        f"&encoding={encoding}"
        f"&sample_rate={sample_rate}"
        "&channels=1"
        "&interim_results=true"
        "&utterance_end_ms=1000"
        "&vad_events=true"
        "&smart_format=true"
        "&endpointing=200"
    )


class DeepgramClient:
    def __init__(
        self,
        on_transcript: Callable[[str, bool, bool], Awaitable[None]],
        on_speech_started: Callable[[], Awaitable[None]],
        on_interim_final: Optional[Callable[[str], Awaitable[None]]] = None,
        encoding: str = "mulaw",     # phone default; browser uses "linear16"
        sample_rate: int = 8000,     # phone default; browser uses 16000
    ):
        self._on_transcript = on_transcript
        self._on_speech_started = on_speech_started
        self._on_interim_final = on_interim_final
        self._url = _build_url(encoding, sample_rate)
        self._ws = None
        self._receive_task: Optional[asyncio.Task] = None

    async def connect(self) -> None:
        headers = {"Authorization": f"Token {settings.DEEPGRAM_API_KEY}"}
        self._ws = await websockets.connect(self._url, additional_headers=headers)
        self._receive_task = asyncio.create_task(self._receive_loop())

    async def send_audio(self, audio_bytes: bytes) -> None:
        if self._ws:
            try:
                await self._ws.send(audio_bytes)
            except Exception:
                pass

    async def close(self) -> None:
        # Close the socket first so the receive loop exits cleanly,
        # then await the task so no orphaned future logs a stray close error
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except (asyncio.CancelledError, Exception):
                pass

    async def _receive_loop(self) -> None:
        try:
            async for raw in self._ws:
                data = json.loads(raw)
                event_type = data.get("type")

                if event_type == "SpeechStarted":
                    await self._on_speech_started()

                elif event_type == "Results":
                    alt = data.get("channel", {}).get("alternatives", [{}])[0]
                    transcript = alt.get("transcript", "").strip()
                    is_final = data.get("is_final", False)
                    speech_final = data.get("speech_final", False)

                    if transcript:
                        # is_final=True but speech_final=False: utterance confirmed,
                        # silence detection still running. Use this window to prefetch RAG.
                        if is_final and not speech_final and self._on_interim_final:
                            await self._on_interim_final(transcript)

                        await self._on_transcript(transcript, is_final, speech_final)

        except (websockets.ConnectionClosed, asyncio.CancelledError):
            pass
        except Exception as e:
            print(f"[Deepgram] receive loop error: {e}")
