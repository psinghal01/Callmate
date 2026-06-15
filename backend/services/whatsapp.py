"""Opt-in WhatsApp follow-up messaging via Meta Cloud API."""

from __future__ import annotations

import re
from config import settings
from services.db import execute, fetch_val, get_http_client


async def send_followup_whatsapp(
    conversation_id: str,
    phone_number: str,
    business_name: str,
) -> dict[str, str]:
    """Send a WhatsApp template follow-up if enabled and configured."""
    if not settings.WHATSAPP_ENABLED:
        return {"status": "skipped", "reason": "whatsapp_disabled"}
    if not settings.WHATSAPP_TOKEN or not settings.WHATSAPP_PHONE_NUMBER_ID:
        return {"status": "skipped", "reason": "missing_credentials"}

    biz_enabled = await fetch_val(
        """
        SELECT b.whatsapp_enabled
        FROM conversations c
        JOIN businesses b ON b.id = c.business_id
        WHERE c.id = $1::uuid
        """,
        conversation_id,
    )
    if not biz_enabled:
        return {"status": "skipped", "reason": "business_whatsapp_disabled"}

    wa_phone = re.sub(r"\D", "", phone_number or "")
    if len(wa_phone) < 7 or (phone_number or "").strip().lower() == "unknown":
        return {"status": "skipped", "reason": "invalid_phone"}
    api_version = settings.WHATSAPP_API_VERSION.strip() or "v21.0"
    url = f"https://graph.facebook.com/{api_version}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {settings.WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": wa_phone,
        "type": "template",
        "template": {
            "name": settings.WHATSAPP_TEMPLATE_NAME,
            "language": {"code": settings.WHATSAPP_TEMPLATE_LANG.strip() or "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": business_name or "our team"}],
                }
            ],
        },
    }

    try:
        client = get_http_client()
        resp = await client.post(url, headers=headers, json=payload, timeout=15)
        resp.raise_for_status()
        await execute(
            "UPDATE conversations SET followup_sent = TRUE WHERE id = $1::uuid",
            conversation_id,
        )
        return {"status": "sent"}
    except Exception as e:
        print(f"[WhatsApp] follow-up failed: {e}")
        return {"status": "failed", "reason": str(e)[:120]}
