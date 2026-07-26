"""
Browser demo WebSocket — mic in, speaker out, live transcript.
Reuses the same Deepgram -> Claude+RAG -> ElevenLabs core as the phone path,
but with browser-native audio (linear16 / pcm_16000) instead of Twilio mulaw.

Protocol:
  browser -> server:
    - binary frames = raw PCM16 mono @16kHz mic audio
    - {"type":"start","business_id": "..."}  (optional; defaults to demo business)
  server -> browser:
    - binary frames = raw PCM16 mono @16kHz TTS audio to play
    - {"type":"transcript","role":"user|assistant","text": "..."}
    - {"type":"status","text": "..."}
    - {"type":"ended","reason": "..."}
"""
import asyncio
import os
import time
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from services.deepgram_client import DeepgramClient
from services.elevenlabs_client import ElevenLabsStream
from services.claude_client import stream_response
from services.rag import retrieve
from services.db import get_db, run
from services import guardrails
from prompts.system_prompt import build as build_system_prompt

router = APIRouter()

# Default persona for the public demo
_DEMO_BUSINESS_ID = "02a4abd7-cb30-4a66-b2be-6ddab832b2c4"  # Aaditya Rentals
_GREETING = "Hi there, thanks for calling! How can I help you today?"

# Guardrails for a public demo (env-tunable)
_SESSION_LIMIT_S = int(os.environ.get("DEMO_SESSION_SECONDS", "120"))


class DemoSession:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.business: dict = {}
        self.business_id: str = _DEMO_BUSINESS_ID
        self.has_knowledge = False
        self.history: list = []
        self.is_processing = False
        self.is_speaking = False
        self.ready_at = 0.0
        self.cached_knowledge = ""


@router.websocket("/demo-stream")
async def demo_stream(websocket: WebSocket):
    await websocket.accept()

    # Guardrail: reserve a session slot (concurrent + per-IP + global daily caps).
    ip = guardrails.client_ip(websocket.headers)
    ok, reason = await guardrails.try_start_session(ip)
    if not ok:
        try:
            await websocket.send_text(json.dumps({"type": "ended", "reason": reason}))
            await websocket.close()
        except Exception:
            pass
        return

    sess = DemoSession(websocket)
    deepgram: DeepgramClient | None = None
    started = time.time()
    is_ephemeral = False

    # Business can be overridden via ?business_id= (ephemeral BYO-knowledge demo)
    qp = websocket.query_params.get("business_id")
    if qp:
        sess.business_id = qp

    async def send_json(obj):
        try:
            await websocket.send_text(json.dumps(obj))
        except Exception:
            pass

    try:
        # Load the demo business
        try:
            db = get_db()
            biz = await run(lambda: db.table("businesses")
                .select("name, persona_name, tone, plan")
                .eq("id", sess.business_id).single().execute())
            sess.business = biz.data or {}
            is_ephemeral = (sess.business.get("plan") == "ephemeral_demo")
            doc = await run(lambda: db.table("documents")
                .select("id", count="exact")
                .eq("business_id", sess.business_id)
                .eq("status", "ready").limit(1).execute())
            sess.has_knowledge = (doc.count or 0) > 0
        except Exception as e:
            print(f"[Demo] setup error: {e}")

        # Connect Deepgram in browser mode (linear16 @ 16kHz)
        deepgram = DeepgramClient(
            on_transcript=lambda t, f, sf: _on_transcript(t, sf, sess, send_json),
            on_speech_started=lambda: asyncio.sleep(0),
            encoding="linear16",
            sample_rate=16000,
        )
        await deepgram.connect()

        biz_name = sess.business.get("name", "")
        await send_json({"type": "status", "text": f"Connected — {biz_name}" if biz_name else "Connected"})
        greeting = (
            f"Hi there, thanks for calling {biz_name}! How can I help you today?"
            if is_ephemeral and biz_name else _GREETING
        )
        sess.ready_at = time.time() + 2.0
        asyncio.create_task(_speak(sess, greeting, send_json))

        # Main receive loop
        while True:
            if time.time() - started > _SESSION_LIMIT_S:
                await send_json({"type": "ended", "reason": "Demo session limit reached (2 min)."})
                break

            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break

            if "bytes" in msg and msg["bytes"] is not None:
                sess._mic_bytes = getattr(sess, "_mic_bytes", 0) + len(msg["bytes"])
                if sess._mic_bytes // 32000 != (sess._mic_bytes - len(msg["bytes"])) // 32000:
                    print(f"[Demo] mic={sess._mic_bytes}B sent-to-browser={getattr(sess,'_audio_sent',0)}B")
                await deepgram.send_audio(msg["bytes"])
            elif "text" in msg and msg["text"]:
                try:
                    data = json.loads(msg["text"])
                    if data.get("type") == "start" and data.get("business_id"):
                        sess.business_id = data["business_id"]
                except Exception:
                    pass

    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[Demo] error: {e}")
    finally:
        await guardrails.end_session()
        if deepgram:
            await deepgram.close()
        # Tear down the throwaway knowledge base the moment the visitor leaves
        if is_ephemeral:
            from routers.demo_knowledge import delete_ephemeral_business
            await delete_ephemeral_business(sess.business_id)
            print(f"[Demo] deleted ephemeral business {sess.business_id}")


async def _on_transcript(transcript, speech_final, sess: DemoSession, send_json):
    if transcript:
        print(f"[Demo] deepgram: '{transcript}' final={speech_final}")
    if not speech_final or not transcript or sess.is_processing:
        return
    if time.time() < sess.ready_at:
        return

    sess.is_processing = True
    sess.history.append({"role": "user", "content": transcript})
    await send_json({"type": "transcript", "role": "user", "text": transcript})
    asyncio.create_task(_generate(sess, send_json))


async def _generate(sess: DemoSession, send_json):
    el: ElevenLabsStream | None = None
    try:
        last = sess.history[-1]["content"]
        knowledge = ""
        if sess.has_knowledge:
            try:
                knowledge = await retrieve(sess.business_id, last)
                if knowledge:
                    sess.cached_knowledge = knowledge
                else:
                    knowledge = sess.cached_knowledge
            except Exception as e:
                print(f"[Demo] RAG error: {e}")

        biz = sess.business or {}
        system = build_system_prompt(
            business_name=biz.get("name", ""),
            persona_name=biz.get("persona_name", "Aria"),
            tone=biz.get("tone", "warm, professional"),
            knowledge=knowledge,
        )

        el = ElevenLabsStream(
            on_audio_chunk=lambda c: _forward_audio(sess, c),
            output_format="pcm_16000",
        )
        await el.start()
        sess.is_speaking = True

        async def on_text(token: str):
            if sess.is_speaking:
                await el.send(token)

        full = await stream_response(system=system, history=sess.history, on_text=on_text)
        if sess.is_speaking:
            await el.finish()

        sess.history.append({"role": "assistant", "content": full})
        await send_json({"type": "transcript", "role": "assistant", "text": full})
    except Exception as e:
        print(f"[Demo] generate error: {e}")
    finally:
        sess.is_speaking = False
        sess.is_processing = False
        # No post-speech cooldown — the browser gates the mic to real playback,
        # so there's no echo and the caller can talk the instant Aria stops.
        if el:
            await el.close()


async def _speak(sess: DemoSession, text: str, send_json):
    """One-shot phrase (greeting) via the streaming client."""
    el = ElevenLabsStream(
        on_audio_chunk=lambda c: _forward_audio(sess, c),
        output_format="pcm_16000",
    )
    try:
        await el.start()
        sess.is_speaking = True
        await el.send(text)
        await el.finish()
        await send_json({"type": "transcript", "role": "assistant", "text": text})
    except Exception as e:
        print(f"[Demo] greeting error: {e}")
    finally:
        sess.is_speaking = False
        await el.close()


async def _forward_audio(sess: DemoSession, audio_bytes: bytes):
    try:
        await sess.ws.send_bytes(audio_bytes)
        sess._audio_sent = getattr(sess, "_audio_sent", 0) + len(audio_bytes)
    except Exception as e:
        print(f"[Demo] audio forward error: {e}")
