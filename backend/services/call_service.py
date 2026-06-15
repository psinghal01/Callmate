"""Outbound call initiation supporting Twilio and Exotel."""

from __future__ import annotations

import uuid
from fastapi import HTTPException

from config import settings
from services.db import fetch_one, fetch_val, get_http_client, normalize_host, parse_uuid


async def initiate_outbound_call(business_id: str, to_number: str) -> dict[str, str]:
    biz_uuid = parse_uuid(business_id, "business_id")
    phone = to_number.strip()
    if not phone or len(phone) < 7:
        raise HTTPException(400, "Valid destination phone number is required")

    biz = await fetch_one(
        "SELECT id, phone_number FROM businesses WHERE id = $1::uuid LIMIT 1",
        biz_uuid,
    )
    if not biz:
        raise HTTPException(404, "Business not found")

    provider = settings.CALL_PROVIDER.strip().lower()
    conv_id = str(uuid.uuid4())
    if provider == "twilio":
        call_sid = await _call_twilio(str(biz_uuid), phone, biz.get("phone_number") or "")
    elif provider == "exotel":
        call_sid = await _call_exotel(phone)
    else:
        raise HTTPException(400, f"Unsupported CALL_PROVIDER: {provider}")

    saved_id = await fetch_val(
        """
        INSERT INTO conversations (id, business_id, call_sid, caller_number, direction, status)
        VALUES ($1::uuid, $2::uuid, $3, $4, 'outbound', 'active')
        ON CONFLICT (call_sid) DO UPDATE SET call_sid = EXCLUDED.call_sid
        RETURNING id
        """,
        conv_id,
        biz_uuid,
        call_sid,
        phone,
    )
    return {
        "conversation_id": str(saved_id or conv_id),
        "call_sid": call_sid,
        "provider": provider,
        "status": "initiated",
    }


async def _call_twilio(business_id: str, to_number: str, biz_phone: str) -> str:
    from_number = settings.TWILIO_PHONE_NUMBER or biz_phone
    if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN or not from_number:
        raise HTTPException(400, "Twilio outbound credentials or caller number not configured")
    host = normalize_host(settings.SERVER_HOST)
    if not host:
        raise HTTPException(400, "SERVER_HOST must be configured for Twilio callbacks")

    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Calls.json"
    webhook_url = f"https://{host}/incoming-call?business_id={business_id}"

    client = get_http_client()
    resp = await client.post(
        url,
        auth=(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN),
        data={"To": to_number, "From": from_number, "Url": webhook_url},
    )
    if resp.status_code >= 400:
        raise HTTPException(502, f"Twilio outbound error: {resp.text[:200]}")
    try:
        sid = resp.json().get("sid")
    except Exception as exc:
        raise HTTPException(502, "Invalid JSON response from Twilio") from exc
    if not sid:
        raise HTTPException(502, "Twilio response missing call sid")
    return str(sid)


async def _call_exotel(to_number: str) -> str:
    if (
        not settings.EXOTEL_API_KEY
        or not settings.EXOTEL_API_TOKEN
        or not settings.EXOTEL_SID
        or not settings.EXOTEL_CALLER_ID
    ):
        raise HTTPException(400, "Exotel outbound credentials are not configured")

    subdomain = normalize_host(settings.EXOTEL_SUBDOMAIN) or "api.exotel.com"
    url = f"https://{subdomain}/v1/Accounts/{settings.EXOTEL_SID}/Calls/connect.json"
    form_data: dict[str, str] = {"From": to_number, "CallerId": settings.EXOTEL_CALLER_ID}
    if settings.EXOTEL_APP_URL.strip():
        form_data["Url"] = settings.EXOTEL_APP_URL.strip()
    client = get_http_client()
    resp = await client.post(
        url,
        auth=(settings.EXOTEL_API_KEY, settings.EXOTEL_API_TOKEN),
        data=form_data,
    )
    if resp.status_code >= 400:
        raise HTTPException(502, f"Exotel outbound error: {resp.text[:200]}")
    try:
        data = resp.json()
    except Exception as exc:
        raise HTTPException(502, "Invalid JSON response from Exotel") from exc
    return str((data.get("Call") or {}).get("Sid") or f"exotel_{uuid.uuid4().hex[:12]}")
