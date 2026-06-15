"""
Browser demo WebSocket — mic in, speaker out, live transcript.
Uses Sarvam Saaras v3 (ASR) -> Sarvam-M + RAG -> Sarvam Bulbul v3 (TTS)
with clean asyncio.Event barge-in support.

Protocol:
  browser -> server:
    - binary frames = raw PCM16 mono @16kHz mic audio
    - {"type":"start","business_id": "..."}  (optional; defaults to demo business)
  server -> browser:
    - binary frames = MP3 audio chunks to play
    - {"type":"transcript","role":"user|assistant","text": "..."}
    - {"type":"status","text": "..."}
    - {"type":"barge_in"}
    - {"type":"ended","reason": "..."}
"""
import asyncio
import json
import time
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from config import settings
from services import guardrails
from services.db import fetch_one, parse_uuid, spawn_task
from services.evals import fire_eval
from services.language import LanguageState
from services.sarvam_asr import ASREvent, ASREventType, SarvamASRSession
from services.sarvam_tts import synthesize_stream
from services.voice_pipeline import (
    cancel_turn_and_reset,
    generate_turn_reply,
    has_ready_knowledge,
    retrieve_turn_knowledge,
    shutdown_stream,
)

router = APIRouter()

_GREETING = "Hi there, thanks for calling! How can I help you today?"
_active_ephemeral_conns: dict[str, int] = {}


class DemoSession:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.business: dict = {}
        self.business_id: str = settings.DEMO_BUSINESS_ID
        self.has_knowledge = False
        self.history: list[dict[str, str]] = []
        self.is_speaking = False
        self.ready_at = 0.0
        self.cached_knowledge = ""
        self.cancel_event = asyncio.Event()
        self.language_state = LanguageState()
        self.turn_task: asyncio.Task | None = None
        self.audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=256)


async def _load_business(sess: DemoSession) -> bool:
    """Load business config and knowledge flag. Returns True if ephemeral demo."""
    try:
        if sess.business_id:
            row = await fetch_one(
                "SELECT id, name, persona_name, tone, plan FROM businesses WHERE id = $1::uuid LIMIT 1",
                sess.business_id,
            )
        else:
            row = await fetch_one(
                "SELECT id, name, persona_name, tone, plan FROM businesses WHERE plan <> 'ephemeral_demo' LIMIT 1"
            )

        sess.business = row or {}
        if row and row.get("id"):
            sess.business_id = str(row["id"])
        sess.has_knowledge = await has_ready_knowledge(sess.business_id)
        return sess.business.get("plan") == "ephemeral_demo"
    except Exception as e:
        print(f"[Demo] setup error: {e}")
        sess.business = {}
        sess.has_knowledge = False
        return False


@router.websocket("/demo-stream")
async def demo_stream(websocket: WebSocket):
    await websocket.accept()

    sess = DemoSession(websocket)
    asr_task: asyncio.Task | None = None
    started = time.time()
    is_ephemeral = False
    session_started = False

    qp = websocket.query_params.get("business_id")
    if qp:
        try:
            sess.business_id = str(parse_uuid(qp, "business_id"))
        except HTTPException:
            await websocket.send_text(json.dumps({"type": "ended", "reason": "Invalid business_id."}))
            await websocket.close()
            return

    peer = websocket.client.host if websocket.client else "unknown"
    ip = guardrails.client_ip(websocket.headers, peer)
    ok, reason = await guardrails.try_start_session(ip)
    if not ok:
        try:
            await websocket.send_text(json.dumps({"type": "ended", "reason": reason}))
            await websocket.close()
        except Exception:
            pass
        return
    session_started = True

    async def send_json(obj: dict) -> None:
        try:
            await websocket.send_text(json.dumps(obj))
        except Exception:
            pass

    async def send_bytes(data: bytes) -> None:
        try:
            await websocket.send_bytes(data)
        except Exception:
            pass

    async def on_asr_event(event: ASREvent) -> None:
        if event.type == ASREventType.SPEECH_START:
            if time.time() < sess.ready_at:
                return
            if sess.is_speaking or (sess.turn_task and not sess.turn_task.done()):
                sess.cancel_event = await cancel_turn_and_reset(sess.turn_task, sess.cancel_event)
                await send_json({"type": "barge_in"})
        elif event.type == ASREventType.TRANSCRIPT:
            if not event.transcript or time.time() < sess.ready_at:
                return
            sess.cancel_event = await cancel_turn_and_reset(sess.turn_task, sess.cancel_event)
            active_lang = sess.language_state.update(event.transcript)
            sess.history.append({"role": "user", "content": event.transcript})
            await send_json({"type": "transcript", "role": "user", "text": event.transcript})
            sess.turn_task = asyncio.create_task(
                _run_turn(
                    sess, event.transcript, active_lang, sess.cancel_event, send_json, send_bytes, is_ephemeral
                )
            )

    try:
        is_ephemeral = await _load_business(sess)
        if is_ephemeral and sess.business_id:
            _active_ephemeral_conns[sess.business_id] = _active_ephemeral_conns.get(sess.business_id, 0) + 1

        asr = SarvamASRSession(sample_rate=16000)
        asr_task = asyncio.create_task(asr.run(sess.audio_queue, on_asr_event))

        biz_name = sess.business.get("name", "")
        await send_json({"type": "status", "text": f"Connected — {biz_name}" if biz_name else "Connected"})

        greeting = (
            f"Hi there, thanks for calling {biz_name}! How can I help you today?"
            if is_ephemeral and biz_name else _GREETING
        )
        sess.ready_at = time.time() + 2.5
        sess.turn_task = asyncio.create_task(
            _speak_greeting(sess, greeting, sess.cancel_event, send_json, send_bytes)
        )

        while True:
            remaining = settings.DEMO_SESSION_SECONDS - (time.time() - started)
            if remaining <= 0:
                await send_json({
                    "type": "ended",
                    "reason": f"Demo session limit reached ({settings.DEMO_SESSION_SECONDS}s).",
                })
                break

            if asr_task and asr_task.done():
                await send_json({"type": "ended", "reason": "Speech recognition disconnected."})
                break

            try:
                msg = await asyncio.wait_for(websocket.receive(), timeout=min(remaining, 2.0))
            except asyncio.TimeoutError:
                continue

            if msg.get("type") == "websocket.disconnect":
                break

            if msg.get("bytes") is not None:
                try:
                    sess.audio_queue.put_nowait(msg["bytes"])
                except asyncio.QueueFull:
                    pass
            elif msg.get("text"):
                try:
                    data = json.loads(msg["text"])
                    if data.get("type") == "start" and data.get("business_id"):
                        new_bid = str(parse_uuid(str(data["business_id"]), "business_id"))
                        if new_bid != sess.business_id and not is_ephemeral:
                            sess.cancel_event = await cancel_turn_and_reset(sess.turn_task, sess.cancel_event)
                            sess.business_id = new_bid
                            sess.history.clear()
                            sess.cached_knowledge = ""
                            sess.language_state = LanguageState()
                            is_ephemeral = await _load_business(sess)
                            if is_ephemeral and sess.business_id:
                                _active_ephemeral_conns[sess.business_id] = _active_ephemeral_conns.get(sess.business_id, 0) + 1
                            new_name = sess.business.get("name", "")
                            await send_json({"type": "status", "text": f"Connected — {new_name}" if new_name else "Connected"})
                except Exception:
                    pass

    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[Demo] error: {e}")
    finally:
        await shutdown_stream(sess.cancel_event, sess.turn_task, sess.audio_queue, asr_task)
        if session_started:
            await guardrails.end_session()
        if is_ephemeral and sess.business_id:
            remaining_conns = _active_ephemeral_conns.get(sess.business_id, 1) - 1
            if remaining_conns <= 0:
                _active_ephemeral_conns.pop(sess.business_id, None)
                from routers.demo_knowledge import delete_ephemeral_business
                await delete_ephemeral_business(sess.business_id)
            else:
                _active_ephemeral_conns[sess.business_id] = remaining_conns


async def _run_turn(
    sess: DemoSession,
    transcript: str,
    language_code: str,
    cancel_event: asyncio.Event,
    send_json,
    send_bytes,
    is_ephemeral: bool = False,
) -> None:
    try:
        knowledge, sess.cached_knowledge = await retrieve_turn_knowledge(
            sess.business_id,
            sess.has_knowledge,
            transcript,
            sess.history[:-1],
            sess.cached_knowledge,
        )
        if cancel_event.is_set():
            return

        full = await generate_turn_reply(sess.business or {}, sess.history, knowledge, cancel_event)
        if cancel_event.is_set() or not full.strip():
            return

        sess.history.append({"role": "assistant", "content": full})
        await send_json({"type": "transcript", "role": "assistant", "text": full})
        if knowledge and not is_ephemeral:
            spawn_task(fire_eval(sess.business_id, transcript, knowledge, full))

        sess.is_speaking = True
        async for mp3_chunk in synthesize_stream(full, language_code, cancel_event):
            if cancel_event.is_set():
                break
            await send_bytes(mp3_chunk)

    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[Demo] turn error: {e}")
    finally:
        sess.is_speaking = False
        sess.ready_at = time.time() + 0.5


async def _speak_greeting(
    sess: DemoSession,
    text: str,
    cancel_event: asyncio.Event,
    send_json,
    send_bytes,
) -> None:
    try:
        sess.is_speaking = True
        await send_json({"type": "transcript", "role": "assistant", "text": text})
        async for mp3_chunk in synthesize_stream(text, "en-IN", cancel_event):
            if cancel_event.is_set():
                break
            await send_bytes(mp3_chunk)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[Demo] greeting error: {e}")
    finally:
        sess.is_speaking = False
        sess.ready_at = time.time() + 0.5
