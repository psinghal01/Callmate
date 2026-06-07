"""
ElevenLabs TTS — requires Starter plan ($5/mo) or above.
To activate: replace speak_http in elevenlabs_client.py with this module's speak_http.
"""
import httpx
from config import settings

_BASE = "https://api.elevenlabs.io/v1/text-to-speech"
_MODEL = "eleven_turbo_v2_5"   # lowest latency + high quality
_FORMAT = "ulaw_8000"

_VOICE_SETTINGS = {
    "stability": 0.45,
    "similarity_boost": 0.80,
    "style": 0.10,
    "use_speaker_boost": True,
}


async def speak_http(text: str, on_audio_chunk) -> None:
    url = f"{_BASE}/{settings.ELEVENLABS_VOICE_ID}/stream?output_format={_FORMAT}&optimize_streaming_latency=4"
    headers = {
        "xi-api-key": settings.ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "text": text,
        "model_id": _MODEL,
        "voice_settings": _VOICE_SETTINGS,
    }

    chunk_count = 0
    async with httpx.AsyncClient(timeout=30) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            if response.status_code != 200:
                body = await response.aread()
                print(f"[EL] error {response.status_code}: {body[:200]}")
                return
            async for chunk in response.aiter_bytes(chunk_size=2048):
                if chunk:
                    chunk_count += 1
                    await on_audio_chunk(chunk)

    print(f"[EL] done — {chunk_count} chunks")
