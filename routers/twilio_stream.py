import asyncio
import base64
import json
import time
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from models.call_state import CallState
from services.deepgram_client import DeepgramClient
from services.elevenlabs_client import ElevenLabsClient
from services.claude_client import get_response
from services.rag import retrieve
from services.db import get_db, run
from prompts.system_prompt import build as build_system_prompt

router = APIRouter()

_active_calls: dict[str, CallState] = {}
_GREETING = "Thank you for calling. How can I help you today?"
_ESCALATION_KEYWORDS = {"human", "person", "agent", "representative", "manager", "supervisor"}

# Words that signal the user is asking a business question needing RAG
_QUESTION_WORDS = {
    "what", "how", "where", "when", "which", "who", "why",
    "do", "does", "can", "is", "are", "will", "have", "has",
    "price", "cost", "available", "offer", "options", "hire",
    "rent", "vehicle", "car", "truck", "van", "rate", "service",
    "location", "hour", "open", "close", "book", "cheap", "deal",
}


@router.websocket("/media-stream")
async def media_stream(websocket: WebSocket):
    await websocket.accept()

    state: CallState | None = None
    deepgram: DeepgramClient | None = None
    conversation_id: str | None = None

    try:
        async for raw in websocket.iter_text():
            msg = json.loads(raw)
            event = msg.get("event")

            if event == "connected":
                print("[Stream] connected")
                continue

            elif event == "start":
                print("[Stream] start received")
                params = msg["start"].get("customParameters", {})
                business_id = params.get("business_id")
                caller_number = params.get("caller_number", "unknown")
                call_sid = msg["start"]["callSid"]
                stream_sid = msg["streamSid"]

                print(f"[Stream] business_id={business_id} call_sid={call_sid}")

                state = CallState(
                    call_sid=call_sid,
                    stream_sid=stream_sid,
                    websocket=websocket,
                )
                state.business_id = business_id
                _active_calls[call_sid] = state

                # Load business config
                try:
                    db = get_db()
                    biz = await run(lambda: db.table("businesses")
                        .select("name, persona_name, tone, escalation_name")
                        .eq("id", business_id)
                        .single()
                        .execute())
                    state.business = biz.data or {}
                    print(f"[Stream] business loaded: {state.business}")

                    # Check if any docs exist — skip RAG if none
                    try:
                        doc_check = await run(lambda: db.table("documents")
                            .select("id", count="exact")
                            .eq("business_id", business_id)
                            .eq("status", "ready")
                            .limit(1)
                            .execute())
                        state.has_knowledge = (doc_check.count or 0) > 0
                        print(f"[Stream] has_knowledge={state.has_knowledge}")
                    except Exception:
                        state.has_knowledge = False

                except Exception as e:
                    print(f"[Stream] ERROR loading business: {e}")
                    state.business = {}

                # Create conversation record
                try:
                    conversation_id = str(uuid.uuid4())
                    state.conversation_id = conversation_id
                    db = get_db()
                    await run(lambda: db.table("conversations").insert({
                        "id": conversation_id,
                        "business_id": business_id,
                        "call_sid": call_sid,
                        "caller_number": caller_number,
                        "status": "active",
                    }).execute())
                    print(f"[Stream] conversation created: {conversation_id}")
                except Exception as e:
                    print(f"[Stream] ERROR creating conversation: {e}")

                # Connect Deepgram
                try:
                    deepgram = DeepgramClient(
                        on_transcript=lambda t, f, sf: _on_transcript(t, f, sf, state),
                        on_speech_started=lambda: _on_barge_in(state),
                        on_interim_final=lambda t: _on_interim_final(t, state),
                    )
                    await deepgram.connect()
                    print("[Stream] Deepgram connected")
                except Exception as e:
                    print(f"[Stream] ERROR connecting Deepgram: {e}")

                # Block barge-in for 4s — covers Twilio trial message + greeting start
                state.ready_at = time.time() + 4.0

                # Speak greeting
                print("[Stream] starting greeting")
                asyncio.create_task(_safe_speak(state, _GREETING))

            elif event == "media" and deepgram:
                audio = base64.b64decode(msg["media"]["payload"])
                await deepgram.send_audio(audio)

            elif event == "stop":
                print("[Stream] stop received")
                break

    except WebSocketDisconnect:
        print("[Stream] WebSocket disconnected")
    except Exception as e:
        print(f"[Stream] unhandled error: {e}")
    finally:
        if deepgram:
            await deepgram.close()
        if state:
            if state.llm_task and not state.llm_task.done():
                state.llm_task.cancel()
            _active_calls.pop(state.call_sid, None)
        if conversation_id:
            try:
                db = get_db()
                await run(lambda: db.table("conversations").update({
                    "status": "completed",
                    "ended_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", conversation_id).execute())
            except Exception as e:
                print(f"[Stream] ERROR closing conversation: {e}")


# ── Safe wrappers that log exceptions ─────────────────────────────────────────

async def _safe_speak(state: CallState, text: str) -> None:
    try:
        await _speak(state, text)
    except Exception as e:
        print(f"[Speak] ERROR: {e}")


async def _safe_generate(state: CallState, use_filler: bool = False) -> None:
    try:
        await _generate_and_speak(state, use_filler=use_filler)
    except Exception as e:
        print(f"[Generate] ERROR: {e}")


# ── Callbacks ─────────────────────────────────────────────────────────────────

async def _on_barge_in(state: CallState) -> None:
    return  # disabled — phone echo causes false triggers


async def _on_interim_final(transcript: str, state: CallState) -> None:
    """
    Fires when Deepgram confirms an utterance (is_final=True) but before
    the endpointing silence fires (speech_final). Use this ~100ms window
    to start the RAG embedding so it's ready when we actually need it.
    """
    if not state.has_knowledge or state.is_processing:
        return
    if not _needs_rag(transcript):
        return
    if state.prefetch_task and not state.prefetch_task.done():
        return  # already prefetching

    user_msgs = [m["content"] for m in state.conversation_history if m["role"] == "user"]
    query = " ".join(user_msgs[-1:] + [transcript])
    state.prefetch_task = asyncio.create_task(_prefetch_rag(query, state))


async def _prefetch_rag(query: str, state: CallState) -> None:
    try:
        state.prefetched_knowledge = await retrieve(state.business_id, query)
        print(f"[RAG prefetch] {len(state.prefetched_knowledge)} chars ready")
    except Exception as e:
        print(f"[RAG prefetch] error: {e}")


def _needs_rag(text: str) -> bool:
    """True if the message is likely a business question needing retrieval."""
    words = set(text.lower().split())
    return len(words) > 6 or bool(words & _QUESTION_WORDS)


async def _on_transcript(
    transcript: str, is_final: bool, speech_final: bool, state: CallState
) -> None:
    if not speech_final or not transcript or state.is_processing:
        return
    print(f"[Transcript] speech_final: '{transcript}'")
    state.is_processing = True
    state.conversation_history.append({"role": "user", "content": transcript})
    asyncio.create_task(_save_message(state, "user", transcript))

    words = set(transcript.lower().split())
    if words & _ESCALATION_KEYWORDS:
        asyncio.create_task(_handle_escalation(state, transcript))
        return

    state.llm_task = asyncio.create_task(_safe_generate(state))


# ── Core pipeline ─────────────────────────────────────────────────────────────

async def _generate_and_speak(state: CallState, use_filler: bool = False) -> None:
    global _filler_idx
    el: ElevenLabsClient | None = None
    try:
        last_user_msg = state.conversation_history[-1]["content"]
        knowledge = ""

        if state.has_knowledge and _needs_rag(last_user_msg):
            # Wait for prefetch if it's already in flight (started on is_final)
            if state.prefetch_task:
                if not state.prefetch_task.done():
                    await state.prefetch_task
                knowledge = state.prefetched_knowledge
                state.prefetch_task = None
                state.prefetched_knowledge = ""

            # Fallback: prefetch didn't start or returned nothing — fetch now
            if not knowledge:
                try:
                    user_msgs = [m["content"] for m in state.conversation_history if m["role"] == "user"]
                    knowledge = await retrieve(state.business_id, " ".join(user_msgs[-2:]))
                except Exception as e:
                    print(f"[RAG] ERROR: {e}")

            # Cache for next turn
            if knowledge:
                state.cached_knowledge = knowledge

        elif state.has_knowledge and state.cached_knowledge:
            # Short conversational turn — reuse last knowledge, skip new retrieval
            knowledge = state.cached_knowledge

        print(f"[RAG] {len(knowledge)} chars")

        biz = state.business or {}
        system = build_system_prompt(
            business_name=biz.get("name", ""),
            persona_name=biz.get("persona_name", "Aria"),
            tone=biz.get("tone", "warm, professional"),
            knowledge=knowledge,
        )

        # Get full response first — single TTS call = no inter-sentence gaps
        full_response = await get_response(system=system, history=state.conversation_history)
        print(f"[Claude] '{full_response[:80]}'")

        el = ElevenLabsClient(on_audio_chunk=lambda chunk: _forward_audio(state, chunk))
        state.is_speaking = True
        await el.speak(full_response)

        state.conversation_history.append({"role": "assistant", "content": full_response})
        asyncio.create_task(_save_message(state, "assistant", full_response))

    except asyncio.CancelledError:
        print("[Generate] cancelled by barge-in")
    except Exception as e:
        print(f"[Generate] ERROR: {e}")
    finally:
        state.is_speaking = False
        state.is_processing = False
        if el:
            await el.close()


async def _speak(state: CallState, text: str) -> None:
    print(f"[Speak] '{text[:60]}'")
    el = ElevenLabsClient(on_audio_chunk=lambda chunk: _forward_audio(state, chunk))
    try:
        state.is_speaking = True
        await el.speak(text)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[Speak] error: {e}")
    finally:
        state.is_speaking = False


async def _handle_escalation(state: CallState, reason: str) -> None:
    biz = state.business or {}
    escalation_name = biz.get("escalation_name", "our team")
    msg = f"I'll connect you with {escalation_name} right away. Can I take your name and best callback number?"
    await _safe_speak(state, msg)
    asyncio.create_task(_save_message(state, "assistant", msg))
    try:
        db = get_db()
        await run(lambda: db.table("escalations").insert({
            "conversation_id": state.conversation_id,
            "business_id": state.business_id,
            "reason": reason,
            "caller_number": "unknown",
        }).execute())
        await run(lambda: db.table("conversations")
            .update({"status": "escalated"})
            .eq("id", state.conversation_id)
            .execute())
    except Exception as e:
        print(f"[Escalation] ERROR: {e}")
    state.is_processing = False


# ── DB helpers ────────────────────────────────────────────────────────────────

async def _save_message(state: CallState, role: str, content: str) -> None:
    if not state.conversation_id:
        return
    try:
        db = get_db()
        await run(lambda: db.table("messages").insert({
            "conversation_id": state.conversation_id,
            "role": role,
            "content": content,
        }).execute())
    except Exception as e:
        print(f"[DB] ERROR saving message: {e}")


# ── Twilio helpers ────────────────────────────────────────────────────────────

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


async def _send_clear(state: CallState) -> None:
    if not state.websocket or not state.stream_sid:
        return
    try:
        await state.websocket.send_text(json.dumps({
            "event": "clear",
            "streamSid": state.stream_sid,
        }))
    except Exception:
        pass
