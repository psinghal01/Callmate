"""API key authentication and signed WebSocket stream tokens."""
from __future__ import annotations

import hashlib
import hmac
import time
from fastapi import Header, HTTPException
from config import settings

_STREAM_TOKEN_TTL_SECONDS = 300


def require_admin_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Verify ADMIN_API_KEY when configured; no-op when unset for local dev."""
    expected = settings.ADMIN_API_KEY.strip()
    if not expected:
        return
    provided = (x_api_key or "").strip()
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(401, "Unauthorized")


def sign_stream_token(business_id: str, expires_at: int | None = None) -> tuple[str, int]:
    """Create a short-lived HMAC token authorizing a Twilio /media-stream connection."""
    exp = expires_at or int(time.time()) + _STREAM_TOKEN_TTL_SECONDS
    secret = (settings.TWILIO_AUTH_TOKEN or settings.ADMIN_API_KEY or "").encode("utf-8")
    if not secret:
        return "", exp
    msg = f"{business_id}:{exp}".encode("utf-8")
    sig = hmac.new(secret, msg, hashlib.sha256).hexdigest()
    return sig, exp


def verify_stream_token(business_id: str, token: str | None, exp_str: str | None) -> bool:
    """Verify a signed Twilio /media-stream token when a secret is configured."""
    secret = (settings.TWILIO_AUTH_TOKEN or settings.ADMIN_API_KEY or "").encode("utf-8")
    if not secret:
        return False
    if not token or not exp_str:
        return False
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = hmac.new(secret, f"{business_id}:{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(token, expected)
