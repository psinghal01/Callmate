import asyncio
import base64
import json
import re
import time
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from config import settings
from models.call_state import CallState
from services.audio_codec import mulaw_8k_to_pcm16_16k
from services.auth import verify_stream_token
from services.db import execute, fetch_one, fetch_val, spawn_task
from services.evals import fire_eval
from services.sarvam_asr import ASREvent, ASREventType, SarvamASRSession
from services.sarvam_tts import synthesize_stream
from services.scoring import score_conversation
from services.voice_pipeline import (
    cancel_turn_and_reset,
    generate_turn_reply,
    has_ready_knowledge,
    retrieve_turn_knowledge,
    shutdown_stream,
)
from services.whatsapp import send_followup_whatsapp

router = APIRouter()

_GREETING = "Thank you for calling. How can I help you today?"
_ESCALATION_KEYWORDS = {
    "human", "agent", "representative", "manager", "supervisor",
    "insaan", "इंसान", "एजेंट", "मैनेजर",
}
_ESCALATION_PHRASES = (
    "real person", "talk to a person", "speak to a person", "live person",
    "talk to someone", "speak to someone", "agent se baat", "manager se",
)
_WORD_RE = re.compile(r"\w+")


def _should_escalate(transcript: str) -> bool:
    lower = transcript.lower()
    words = set(_WORD_RE.findall(lower))
    return bool(words & _ESCALATION_KEYWORDS) or any(p in lower for p in _ESCALATION_PHRASES)


@router.websocket("/media-stream")
async def media_stream(websocket: WebSocket):
    await websocket.accept()
    state: CallState | None = None

    try:
        async for raw in websocket.iter_text():
            msg = json.loads(raw)
            event = msg.get("event")

            if event == "connected":
                continue

            elif event == "start":
                params = msg["start"].get("customParameters", {})
                business_id = params.get("business_id")
                caller_number = params.get("caller_number", "unknown")
                if (settings.TWILIO_AUTH_TOKEN or settings.ADMIN_API_KEY) and not verify_stream_token(
                    business_id or "", params.get("token"), params.get("exp")
                ):
                    print("[Stream] rejected unauthenticated media-stream start")
                    await websocket.close(code=1008)
                    break
                call_sid = msg["start"]["callSid"]
                stream_sid = msg["streamSid"]

                state = CallState(
                    call_sid=call_sid,
                    stream_sid=stream_sid,
                    websocket=websocket,
                )
                state.business_id = business_id
                state.caller_number = caller_number
                state.started_at = time.time()
                state.ready_at = time.time() + 4.0  # echo guard during greeting

                biz_name = await _lookup_business_name(business_id)
                greeting = (
                    f"Thank you for calling {biz_name}. How can I help you today?"
                    if biz_name else _GREETING
                )
                state.turn_task = asyncio.create_task(
                    _speak_phrase(state, greeting, "en-IN", state.cancel_event)
                )

                asyncio.create_task(_setup_call(state, business_id, call_sid, caller_number))

                try:
                    asr = SarvamASRSession(sample_rate=16000)
                    state.asr_task = asyncio.create_task(
                        asr.run(state.audio_queue, lambda ev: _on_asr_event(state, ev))
                    )
                except Exception as e:
                    print(f"[Stream] ERROR starting Sarvam ASR: {e}")
                    break

            elif event == "media" and state:
                if state.asr_task and state.asr_task.done():
                    print("[Stream] ASR task exited unexpectedly; closing call")
                    break
                mulaw_bytes = base64.b64decode(msg["media"]["payload"])
                pcm16_bytes = mulaw_8k_to_pcm16_16k(mulaw_bytes)
                if pcm16_bytes:
                    try:
                        state.audio_queue.put_nowait(pcm16_bytes)
                    except asyncio.QueueFull:
                        pass

            elif event == "stop":
                break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[Stream] unhandled error: {e}")
    finally:
        if state:
            await _cleanup_call(state)


async def _lookup_business_name(business_id: str | None) -> str:
    if not business_id:
        return ""
    try:
        row = await fetch_one(
            "SELECT name FROM businesses WHERE id = $1::uuid LIMIT 1",
            business_id,
        )
        return row.get("name", "") if row else ""
    except Exception:
        return ""


async def _setup_call(
    state: CallState, business_id: str | None, call_sid: str, caller_number: str
) -> None:
    if not business_id:
        state.setup_done.set()
        return

    conversation_id = str(uuid.uuid4())
    try:
        biz_row, has_kb, conv_id = await asyncio.gather(
            fetch_one(
                """
                SELECT name, persona_name, tone, escalation_name, whatsapp_enabled, auto_scoring
                FROM businesses WHERE id = $1::uuid LIMIT 1
                """,
                business_id,
            ),
            has_ready_knowledge(business_id),
            fetch_val(
                """
                INSERT INTO conversations (id, business_id, call_sid, caller_number, status)
                VALUES ($1::uuid, $2::uuid, $3, $4, 'active')
                ON CONFLICT (call_sid) DO UPDATE SET status = 'active'
                RETURNING id
                """,
                conversation_id,
                business_id,
                call_sid,
                caller_number,
            ),
        )
        state.conversation_id = str(conv_id) if conv_id else None
        state.business = biz_row or {}
        state.has_knowledge = bool(has_kb)
    except Exception as e:
        print(f"[Setup] ERROR: {e}")
        state.conversation_id = None
        state.business = {}
        state.has_knowledge = False
    finally:
        state.setup_done.set()


async def _on_asr_event(state: CallState, event: ASREvent) -> None:
    if event.type == ASREventType.SPEECH_START:
        if time.time() < state.ready_at:
            return
        if state.is_speaking or (state.turn_task and not state.turn_task.done()):
            state.cancel_event = await cancel_turn_and_reset(state.turn_task, state.cancel_event)
            await _clear_twilio_audio(state)
        return

    if event.type != ASREventType.TRANSCRIPT or not event.transcript:
        return
    if time.time() < state.ready_at:
        return

    if not state.setup_done.is_set():
        try:
            await asyncio.wait_for(state.setup_done.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            pass

    state.cancel_event = await cancel_turn_and_reset(state.turn_task, state.cancel_event)
    active_lang = state.language_state.update(event.transcript)

    state.conversation_history.append({"role": "user", "content": event.transcript})
    spawn_task(_save_message(state, "user", event.transcript))

    if _should_escalate(event.transcript):
        state.turn_task = asyncio.create_task(
            _handle_escalation(state, event.transcript, active_lang, state.cancel_event)
        )
        return

    state.turn_task = asyncio.create_task(
        _run_turn(state, event.transcript, active_lang, state.cancel_event)
    )


async def _run_turn(
    state: CallState,
    transcript: str,
    language_code: str,
    cancel_event: asyncio.Event,
) -> None:
    try:
        knowledge, state.cached_knowledge = await retrieve_turn_knowledge(
            state.business_id,
            state.has_knowledge,
            transcript,
            state.conversation_history[:-1],
            state.cached_knowledge,
        )
        if cancel_event.is_set():
            return

        full_response = await generate_turn_reply(
            state.business or {}, state.conversation_history, knowledge, cancel_event
        )
        if cancel_event.is_set() or not full_response.strip():
            return

        state.conversation_history.append({"role": "assistant", "content": full_response})
        spawn_task(_save_message(state, "assistant", full_response))
        if knowledge and state.business_id:
            spawn_task(
                fire_eval(
                    state.business_id,
                    transcript,
                    knowledge,
                    full_response,
                    conversation_id=state.conversation_id,
                )
            )

        await _speak_phrase(state, full_response, language_code, cancel_event)

    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[Generate] ERROR: {e}")


async def _speak_phrase(
    state: CallState,
    text: str,
    language_code: str,
    cancel_event: asyncio.Event,
) -> None:
    try:
        state.is_speaking = True
        async for mulaw_chunk in synthesize_stream(
            text=text,
            language_code=language_code,
            cancel_event=cancel_event,
            output_audio_codec="mulaw",
            speech_sample_rate=8000,
        ):
            if cancel_event.is_set():
                break
            await _forward_audio(state, mulaw_chunk)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[Speak] error: {e}")
    finally:
        state.is_speaking = False
        state.ready_at = time.time() + 0.6


async def _handle_escalation(
    state: CallState,
    reason: str,
    language_code: str,
    cancel_event: asyncio.Event,
) -> None:
    biz = state.business or {}
    escalation_name = biz.get("escalation_name") or "our team"
    msg = f"I'll connect you with {escalation_name} right away. Can I take your name and best callback number?"
    state.conversation_history.append({"role": "assistant", "content": msg})

    if state.conversation_id and state.business_id:
        try:
            await execute(
                """
                INSERT INTO escalations (conversation_id, business_id, reason, caller_number)
                VALUES ($1::uuid, $2::uuid, $3, $4)
                """,
                state.conversation_id,
                state.business_id,
                reason,
                state.caller_number,
            )
            await execute(
                "UPDATE conversations SET status = 'escalated' WHERE id = $1::uuid",
                state.conversation_id,
            )
        except Exception as e:
            print(f"[Escalation] ERROR: {e}")

    spawn_task(_save_message(state, "assistant", msg))
    await _speak_phrase(state, msg, language_code, cancel_event)


async def _save_message(state: CallState, role: str, content: str) -> None:
    if not state.conversation_id:
        return
    try:
        await execute(
            "INSERT INTO messages (conversation_id, role, content) VALUES ($1::uuid, $2, $3)",
            state.conversation_id,
            role,
            content,
        )
    except Exception as e:
        print(f"[DB] ERROR saving message: {e}")


async def _forward_audio(state: CallState, audio_bytes: bytes) -> None:
    if not state.websocket or not state.stream_sid:
        return
    try:
        await state.websocket.send_text(json.dumps({
            "event": "media",
            "streamSid": state.stream_sid,
            "media": {"payload": base64.b64encode(audio_bytes).decode()},
        }))
    except Exception as e:
        print(f"[Audio] forward error: {e}")


async def _clear_twilio_audio(state: CallState) -> None:
    if not state.websocket or not state.stream_sid:
        return
    try:
        await state.websocket.send_text(json.dumps({
            "event": "clear",
            "streamSid": state.stream_sid,
        }))
    except Exception:
        pass


async def _cleanup_call(state: CallState) -> None:
    await shutdown_stream(state.cancel_event, state.turn_task, state.audio_queue, state.asr_task)

    if state.conversation_id:
        duration = int(time.time() - state.started_at) if state.started_at else 0
        try:
            row = await fetch_one(
                """
                UPDATE conversations
                SET status = CASE WHEN status = 'escalated' THEN 'escalated' ELSE 'completed' END,
                    ended_at = $1,
                    duration_seconds = $2
                WHERE id = $3::uuid
                RETURNING status
                """,
                datetime.now(timezone.utc),
                duration,
                state.conversation_id,
            )
            escalated = bool(row and row.get("status") == "escalated")
            await _post_call_actions(state, duration, escalated)
        except Exception as e:
            print(f"[Stream] ERROR closing conversation: {e}")


async def _post_call_actions(state: CallState, duration: int, escalated: bool) -> None:
    if not state.conversation_id:
        return
    biz = state.business or {}
    tier = "cold"
    if settings.LEAD_SCORING_ENABLED and biz.get("auto_scoring", True):
        try:
            res = await score_conversation(
                state.conversation_id,
                state.conversation_history,
                duration,
                escalated=escalated,
            )
            tier = str(res.get("lead_tier", "cold"))
        except Exception as e:
            print(f"[Scoring] background scoring error: {e}")

    if biz.get("whatsapp_enabled") and tier in ("hot", "warm"):
        await send_followup_whatsapp(
            state.conversation_id,
            state.caller_number,
            biz.get("name", ""),
        )
