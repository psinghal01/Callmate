import asyncio
import base64
import json
import time
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from models.call_state import CallState
from services.deepgram_client import DeepgramClient
from services.elevenlabs_client import ElevenLabsClient, ElevenLabsStream
from services.claude_client import stream_response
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
                state.caller_number = caller_number
                state.started_at = time.time()
                _active_calls[call_sid] = state

                # Block barge-in window
                state.ready_at = time.time() + 4.0

                # Quick name lookup only (~100ms) so greeting is personalised
                try:
                    db = get_db()
                    name_result = await run(lambda: db.table("businesses")
                        .select("name")
                        .eq("id", business_id)
                        .single()
                        .execute())
                    biz_name = name_result.data.get("name", "") if name_result.data else ""
                except Exception:
                    biz_name = ""

                greeting = (
                    f"Thank you for calling {biz_name}. How can I help you today?"
                    if biz_name else _GREETING
                )
                asyncio.create_task(_safe_speak(state, greeting))

                # Full DB setup runs in parallel while greeting plays
                asyncio.create_task(_setup_call(
                    state, business_id, call_sid, caller_number
                ))

                # Connect Deepgram in parallel too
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

            # Close the conversation record with duration (skip if escalated)
            if state.conversation_id:
                duration = int(time.time() - state.started_at) if state.started_at else None
                try:
                    db = get_db()
                    await run(lambda: db.table("conversations").update({
                        "status": "completed",
                        "ended_at": datetime.now(timezone.utc).isoformat(),
                        "duration_seconds": duration,
                    }).eq("id", state.conversation_id)
                      .neq("status", "escalated")
                      .execute())
                    print(f"[Stream] conversation closed — {duration}s")
                except Exception as e:
                    print(f"[Stream] ERROR closing conversation: {e}")


# ── Safe wrappers that log exceptions ─────────────────────────────────────────

async def _safe_speak(state: CallState, text: str) -> None:
    try:
        await _speak(state, text)
    except Exception as e:
        print(f"[Speak] ERROR: {e}")


async def _safe_generate(state: CallState) -> None:
    try:
        await _generate_and_speak(state)
    except Exception as e:
        print(f"[Generate] ERROR: {e}")


# ── Callbacks ─────────────────────────────────────────────────────────────────

async def _setup_call(
    state: CallState, business_id: str, call_sid: str, caller_number: str
) -> None:
    """Runs all DB setup in parallel while the greeting is playing."""
    conversation_id = str(uuid.uuid4())
    state.conversation_id = conversation_id
    db = get_db()
    try:
        # Parallel: load business config + check knowledge + create conversation
        biz_result, doc_result, _ = await asyncio.gather(
            run(lambda: db.table("businesses")
                .select("name, persona_name, tone, escalation_name")
                .eq("id", business_id).single().execute()),
            run(lambda: db.table("documents")
                .select("id", count="exact")
                .eq("business_id", business_id)
                .eq("status", "ready").limit(1).execute()),
            run(lambda: db.table("conversations").insert({
                "id": conversation_id,
                "business_id": business_id,
                "call_sid": call_sid,
                "caller_number": caller_number,
                "status": "active",
            }).execute()),
            return_exceptions=True,
        )
        state.business = biz_result.data if hasattr(biz_result, "data") else {}
        state.has_knowledge = (doc_result.count or 0) > 0 if hasattr(doc_result, "count") else False
        print(f"[Setup] business={state.business.get('name')} has_knowledge={state.has_knowledge}")
    except Exception as e:
        print(f"[Setup] ERROR: {e}")
        state.business = {}
    finally:
        # Unblock any transcript that arrived before setup finished
        state.setup_done.set()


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
    # Cancel any existing prefetch before starting a new one
    if state.prefetch_task and not state.prefetch_task.done():
        state.prefetch_task.cancel()
        state.prefetch_task = None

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
    if time.time() < state.ready_at:
        print(f"[Transcript] ignored (cooldown): '{transcript}'")
        return

    print(f"[Transcript] speech_final: '{transcript}'")
    state.is_processing = True

    # Wait for DB setup to finish if the caller spoke very early (within ~600ms)
    if not state.setup_done.is_set():
        try:
            await asyncio.wait_for(state.setup_done.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            pass

    state.conversation_history.append({"role": "user", "content": transcript})
    asyncio.create_task(_save_message(state, "user", transcript))

    words = set(transcript.lower().split())
    if words & _ESCALATION_KEYWORDS:
        asyncio.create_task(_handle_escalation(state, transcript))
        return

    state.llm_task = asyncio.create_task(_safe_generate(state))


# ── Core pipeline ─────────────────────────────────────────────────────────────

async def _generate_and_speak(state: CallState) -> None:
    el: ElevenLabsStream | None = None
    t0 = time.time()
    first_audio_logged = False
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

            if knowledge:
                state.cached_knowledge = knowledge
            else:
                # Retrieval found nothing (e.g. misheard word) — reuse last good
                # knowledge so Aria still answers instead of deflecting to a human
                knowledge = state.cached_knowledge

        elif state.has_knowledge and state.cached_knowledge:
            # Short conversational turn — reuse last knowledge, skip new retrieval
            knowledge = state.cached_knowledge

        t_rag = time.time()
        print(f"[RAG] {len(knowledge)} chars ({(t_rag - t0) * 1000:.0f}ms)")

        biz = state.business or {}
        system = build_system_prompt(
            business_name=biz.get("name", ""),
            persona_name=biz.get("persona_name", "Aria"),
            tone=biz.get("tone", "warm, professional"),
            knowledge=knowledge,
        )

        # Open EL WebSocket, then stream Claude's tokens straight in as they
        # generate — first audio plays after the first few words, not the whole reply
        el = ElevenLabsStream(on_audio_chunk=lambda chunk: _on_audio(state, chunk))
        await el.start()
        state.is_speaking = True
        t_el_ready = time.time()

        # Capture first-audio timing through a closure flag
        state._first_audio_at = 0.0

        async def on_text(token: str) -> None:
            if state.is_speaking:
                await el.send(token)

        full_response = await stream_response(
            system=system,
            history=state.conversation_history,
            on_text=on_text,
        )
        t_first = getattr(state, "_first_audio_at", 0.0)
        ttfa = (t_first - t0) * 1000 if t_first else -1
        print(f"[Claude] '{full_response[:60]}' | EL-open={(t_el_ready - t_rag)*1000:.0f}ms first-audio={ttfa:.0f}ms")

        if state.is_speaking:
            await el.finish()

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
        # Cooldown: ignore transcripts for 0.8s after Aria stops speaking, so her
        # own voice echoing back through the phone mic doesn't trigger a new response
        state.ready_at = time.time() + 0.8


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
            "caller_number": state.caller_number,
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

async def _on_audio(state: CallState, audio_bytes: bytes) -> None:
    """Timestamp the first audio chunk of a response, then forward it."""
    if not getattr(state, "_first_audio_at", 0.0):
        state._first_audio_at = time.time()
    await _forward_audio(state, audio_bytes)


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
