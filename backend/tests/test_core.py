import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from config import settings
from main import app
from routers.twilio_stream import _should_escalate
from routers.twilio_webhook import _compute_twilio_signature, _twiml_say
from services import guardrails
from services.audio_codec import mulaw_8k_to_pcm16_16k
from services.auth import verify_stream_token
from services.call_service import initiate_outbound_call
from services.db import is_zero_rows, normalize_host, parse_uuid, to_pgvector
from services.evals import _clamp_score, _parse_judge_json
from services.language import LanguageState, detect_language, is_code_mixed
from services.llm_client import stream_response
from services.md_chunker import chunk_markdown, chunk_text
from services.rag import is_general_greeting, validate_external_url
from services.scoring import score_conversation
from services.upload_utils import read_pdf_upload
from services.voice_pipeline import retrieve_turn_knowledge
from services.whatsapp import send_followup_whatsapp


def test_audio_codec_empty_and_upsample():
    assert mulaw_8k_to_pcm16_16k(b"") == b""
    out = mulaw_8k_to_pcm16_16k(b"\xff\x7f\x00\x80")
    assert len(out) == 16  # 4 bytes (8kHz) -> 8 samples * 2 bytes (16kHz PCM16)


def test_language_detection_and_state():
    assert detect_language("Hello, what are your timings?") == "en-IN"
    assert detect_language("नमस्ते मुझे जानकारी चाहिए") == "hi-IN"
    assert detect_language("मला माहिती आहे?") == "mr-IN"
    assert detect_language("haan bhai kitna price hai") == "hi-IN"
    assert is_code_mixed("Hello नमस्ते") is True
    assert is_code_mixed("haan bhai price") is True

    state = LanguageState()
    assert state.update("Hello नमस्ते") == "hi-IN"
    assert state.is_code_mixed is True
    assert state.update("Hello there") == "en-IN"
    assert state.is_code_mixed is False


def test_md_chunker_preserves_headings_and_splits_oversized():
    md = "# Pricing\nBasic plan is $10.\n\n## Enterprise\nCustom pricing."
    chunks = chunk_markdown(md, chunk_size=200, chunk_overlap=20)
    assert len(chunks) >= 1
    assert any("Pricing" in c for c in chunks)
    assert chunk_text("", 100, 10) == []


def test_rag_helpers_and_ssrf_guard():
    assert is_general_greeting("hello") is True
    assert is_general_greeting("What is the price of a 2BHK?") is False

    for bad_url in ("ftp://example.com", "http://127.0.0.1/admin", "http://localhost:8000"):
        try:
            asyncio.run(validate_external_url(bad_url))
            raise AssertionError(f"Expected ValueError for {bad_url}")
        except ValueError:
            pass


def test_evals_json_parsing_and_clamping():
    assert _clamp_score(0) == 1
    assert _clamp_score(9) == 5
    assert _clamp_score("bad") == 3
    parsed = _parse_judge_json('prefix {"relevance_score": 5, "groundedness_score": 4, "reason": "ok"} trailing {x}')
    assert parsed["relevance_score"] == 5


def test_scoring_word_boundaries_and_tiers():
    async def run():
        with (
            patch("services.scoring._score_tone", AsyncMock(return_value=2)),
            patch("services.scoring.execute", AsyncMock(return_value="UPDATE 1")),
        ):
            # "notebook" and "steam" must NOT trigger "book" or "team"
            res_cold = await score_conversation(
                "00000000-0000-0000-0000-000000000001",
                [{"role": "user", "content": "I have a notebook and steam"}],
                duration_seconds=10,
                escalated=False,
            )
            assert res_cold["lead_score"] == 20
            assert res_cold["lead_tier"] == "cold"

            res_hot = await score_conversation(
                "00000000-0000-0000-0000-000000000001",
                [{"role": "user", "content": "I want to book for my team"}],
                duration_seconds=120,
                escalated=False,
            )
            assert res_hot["lead_score"] == 100
            assert res_hot["lead_tier"] == "hot"

            res_hindi = await score_conversation(
                "00000000-0000-0000-0000-000000000001",
                [{"role": "user", "content": "मुझे बुक करना है"}],
                duration_seconds=45,
                escalated=False,
            )
            assert res_hindi["lead_score"] == 70

    asyncio.run(run())


def test_db_helpers_and_guardrails():
    u = parse_uuid("11111111-1111-1111-1111-111111111111")
    assert str(u) == "11111111-1111-1111-1111-111111111111"
    assert to_pgvector([1.0, 0.0]) == "[1.00000000,0.00000000]"
    assert is_zero_rows("UPDATE 0") is True
    assert is_zero_rows("DELETE 0") is True
    assert is_zero_rows("UPDATE 10") is False

    async def run():
        guardrails._active = 0
        guardrails._by_ip = {}
        guardrails._global = {"sessions": 0, "ingests": 0}
        ok, _ = await guardrails.try_start_session("1.2.3.4")
        assert ok is True
        await guardrails.end_session()
        assert guardrails._active == 0

    asyncio.run(run())


def test_voice_pipeline_no_stale_cache():
    async def run():
        with patch("services.voice_pipeline.retrieve", AsyncMock(return_value="")):
            k, cached = await retrieve_turn_knowledge(
                "11111111-1111-1111-1111-111111111111",
                True,
                "unrelated question",
                [],
                "old cached context",
            )
            assert k == ""
            assert cached == "old cached context"

    asyncio.run(run())


def test_api_validation_auth_and_webhook():
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}

    # Invalid UUID returns 400
    assert client.get("/api/conversations?business_id=not-a-uuid").status_code == 400
    # Invalid limit returns 422
    assert client.get("/api/conversations?business_id=11111111-1111-1111-1111-111111111111&limit=0").status_code == 422
    # Empty settings strings are rejected
    assert (
        client.put(
            "/api/settings/11111111-1111-1111-1111-111111111111",
            json={"name": ""},
        ).status_code
        == 422
    )

    # Admin API key enforcement when configured
    orig_key = settings.ADMIN_API_KEY
    try:
        settings.ADMIN_API_KEY = "secret-test-key"
        assert client.get("/api/stats?business_id=11111111-1111-1111-1111-111111111111").status_code == 401
        with (
            patch("routers.stats.fetch_one", AsyncMock(return_value=None)),
            patch("routers.stats.fetch_val", AsyncMock(return_value=0)),
        ):
            ok_resp = client.get(
                "/api/stats?business_id=11111111-1111-1111-1111-111111111111",
                headers={"X-API-Key": "secret-test-key"},
            )
            assert ok_resp.status_code == 200
    finally:
        settings.ADMIN_API_KEY = orig_key

    # XML escaping in _twiml_say
    escaped_resp = _twiml_say("Hello & <team>")
    assert b"&amp; &lt;team&gt;" in escaped_resp.body

    # Webhook fails closed when TWILIO_AUTH_TOKEN is empty
    assert client.post("/incoming-call", data={"To": "+1000", "From": "+2000"}).status_code == 403

    # Valid Twilio signature produces signed <Stream> TwiML
    orig_token = settings.TWILIO_AUTH_TOKEN
    orig_host = settings.SERVER_HOST
    try:
        settings.TWILIO_AUTH_TOKEN = "twilio-test-secret"
        settings.SERVER_HOST = "voice.example.com"
        biz_id = "11111111-1111-1111-1111-111111111111"
        form = {"To": "+1000", "From": "+2000", "Direction": "inbound"}
        url = f"http://testserver/incoming-call?business_id={biz_id}"
        sig = _compute_twilio_signature(url, form, settings.TWILIO_AUTH_TOKEN)
        resp = client.post(
            f"/incoming-call?business_id={biz_id}",
            data=form,
            headers={"x-twilio-signature": sig},
        )
        assert resp.status_code == 200
        assert 'value="+2000"' in resp.text  # inbound keeps From as caller_number
        assert 'name="token"' in resp.text
        assert verify_stream_token(biz_id, resp.text.split('name="token" value="')[1].split('"')[0], resp.text.split('name="exp" value="')[1].split('"')[0]) is True
    finally:
        settings.TWILIO_AUTH_TOKEN = orig_token
        settings.SERVER_HOST = orig_host


def test_normalize_host_and_webhook_strips_scheme():
    assert normalize_host("https://voice.example.com/") == "voice.example.com"
    assert normalize_host("http://voice.example.com") == "voice.example.com"

    client = TestClient(app)
    orig_token = settings.TWILIO_AUTH_TOKEN
    orig_host = settings.SERVER_HOST
    orig_trust = settings.TRUST_PROXY_HEADERS
    try:
        settings.TWILIO_AUTH_TOKEN = "twilio-test-secret"
        settings.SERVER_HOST = "https://voice.example.com/"
        settings.TRUST_PROXY_HEADERS = False
        biz_id = "11111111-1111-1111-1111-111111111111"
        form = {"To": "+1000", "From": "+2000", "Direction": "inbound"}
        http_url = f"http://testserver/incoming-call?business_id={biz_id}"
        https_url = f"https://testserver/incoming-call?business_id={biz_id}"

        # x-forwarded-proto is ignored when TRUST_PROXY_HEADERS is False
        https_sig = _compute_twilio_signature(https_url, form, settings.TWILIO_AUTH_TOKEN)
        r_denied = client.post(
            f"/incoming-call?business_id={biz_id}",
            data=form,
            headers={"x-twilio-signature": https_sig, "x-forwarded-proto": "https"},
        )
        assert r_denied.status_code == 403

        # Valid signature with scheme in SERVER_HOST still emits clean wss:// URL
        http_sig = _compute_twilio_signature(http_url, form, settings.TWILIO_AUTH_TOKEN)
        r_ok = client.post(
            f"/incoming-call?business_id={biz_id}",
            data=form,
            headers={"x-twilio-signature": http_sig},
        )
        assert r_ok.status_code == 200
        assert 'url="wss://voice.example.com/media-stream"' in r_ok.text
    finally:
        settings.TWILIO_AUTH_TOKEN = orig_token
        settings.SERVER_HOST = orig_host
        settings.TRUST_PROXY_HEADERS = orig_trust


def test_settings_rejects_explicit_null_on_not_null_fields():
    client = TestClient(app)
    resp = client.put(
        "/api/settings/11111111-1111-1111-1111-111111111111",
        json={"name": None},
    )
    assert resp.status_code == 422


def test_escalation_detection_multilingual_and_no_false_positive():
    assert _should_escalate("how much per person?") is False
    assert _should_escalate("I want to talk to a real person") is True
    assert _should_escalate("please connect me to a human") is True
    assert _should_escalate("मुझे मैनेजर से बात करनी है") is True
    assert _should_escalate("agent se baat karao") is True


def test_upload_utils_validation():
    async def run():
        bad_ext = UploadFile(filename="notes.txt", file=BytesIO(b"%PDF-1.4"))
        with pytest.raises(HTTPException) as exc:
            await read_pdf_upload(bad_ext, 1024, "1KB")
        assert exc.value.status_code == 400

        empty = UploadFile(filename="doc.pdf", file=BytesIO(b""))
        with pytest.raises(HTTPException):
            await read_pdf_upload(empty, 1024, "1KB")

        fake_pdf = UploadFile(filename="doc.pdf", file=BytesIO(b"not a pdf"))
        with pytest.raises(HTTPException):
            await read_pdf_upload(fake_pdf, 1024, "1KB")

        oversized = UploadFile(filename="doc.pdf", file=BytesIO(b"%PDF-" + b"0" * 2048))
        with pytest.raises(HTTPException):
            await read_pdf_upload(oversized, 1024, "1KB")

        good = UploadFile(filename="doc.pdf", file=BytesIO(b"%PDF-1.4 ok"))
        assert (await read_pdf_upload(good, 1024, "1KB")).startswith(b"%PDF-")

    asyncio.run(run())


def test_llm_stream_fallback_before_and_after_emit():
    async def run():
        chunks: list[str] = []

        async def on_text(t: str) -> None:
            chunks.append(t)

        # Fallback triggers when primary fails before emitting tokens
        with (
            patch("services.llm_client._get_client", return_value=object()),
            patch("services.llm_client._get_fallback_client", return_value=object()),
            patch(
                "services.llm_client._stream_once",
                AsyncMock(side_effect=[RuntimeError("primary down"), "fallback reply"]),
            ),
        ):
            res = await stream_response("sys", [{"role": "user", "content": "hi"}], on_text)
            assert res == "fallback reply"

        # No fallback if primary already emitted partial output
        async def emit_then_fail(_c, _m, _msgs, cb, _cancel):
            await cb("partial")
            raise RuntimeError("mid-stream failure")

        with (
            patch("services.llm_client._get_client", return_value=object()),
            patch("services.llm_client._get_fallback_client", return_value=object()),
            patch("services.llm_client._stream_once", side_effect=emit_then_fail),
            pytest.raises(RuntimeError, match="mid-stream failure"),
        ):
            await stream_response("sys", [{"role": "user", "content": "hi"}], on_text)

    asyncio.run(run())


def test_call_service_and_whatsapp_paths():
    async def run():
        orig_provider = settings.CALL_PROVIDER
        orig_sid = settings.TWILIO_ACCOUNT_SID
        orig_tok = settings.TWILIO_AUTH_TOKEN
        orig_from = settings.TWILIO_PHONE_NUMBER
        orig_host = settings.SERVER_HOST
        try:
            settings.CALL_PROVIDER = "twilio"
            settings.TWILIO_ACCOUNT_SID = "AC123"
            settings.TWILIO_AUTH_TOKEN = "tok"
            settings.TWILIO_PHONE_NUMBER = "+15550001111"
            settings.SERVER_HOST = "https://voice.example.com/"

            fake_resp = MagicMock(status_code=201, text='{"sid":"CA999"}')
            fake_resp.json.return_value = {"sid": "CA999"}
            fake_http = AsyncMock()
            fake_http.post.return_value = fake_resp

            with (
                patch(
                    "services.call_service.fetch_one",
                    AsyncMock(return_value={"id": "11111111-1111-1111-1111-111111111111", "phone_number": None}),
                ),
                patch("services.call_service.fetch_val", AsyncMock(return_value="22222222-2222-2222-2222-222222222222")),
                patch("services.call_service.get_http_client", return_value=fake_http),
            ):
                out = await initiate_outbound_call("11111111-1111-1111-1111-111111111111", "+15559998888")
                assert out["conversation_id"] == "22222222-2222-2222-2222-222222222222"
                assert out["call_sid"] == "CA999"
        finally:
            settings.CALL_PROVIDER = orig_provider
            settings.TWILIO_ACCOUNT_SID = orig_sid
            settings.TWILIO_AUTH_TOKEN = orig_tok
            settings.TWILIO_PHONE_NUMBER = orig_from
            settings.SERVER_HOST = orig_host

        # WhatsApp skips cleanly when disabled or missing creds
        orig_wa = settings.WHATSAPP_ENABLED
        try:
            settings.WHATSAPP_ENABLED = False
            assert (await send_followup_whatsapp("id", "+919876543210", "Biz"))["reason"] == "whatsapp_disabled"
        finally:
            settings.WHATSAPP_ENABLED = orig_wa

    asyncio.run(run())
