import base64
import hashlib
import hmac
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, HTTPException, Request, Response

from config import settings
from services.auth import sign_stream_token
from services.db import fetch_all, fetch_one, normalize_host, parse_uuid

router = APIRouter()


def _twiml_say(message: str, status_code: int = 200) -> Response:
    safe_message = escape(message)
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<Response>\n    <Say>{safe_message}</Say>\n</Response>"
    )
    return Response(content=twiml, media_type="application/xml", status_code=status_code)


def _compute_twilio_signature(url: str, form_data: dict[str, str], auth_token: str) -> str:
    payload = url + "".join(f"{k}{form_data[k]}" for k in sorted(form_data))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("utf-8")


def _is_valid_twilio_signature(request: Request, form_data: dict[str, str]) -> bool:
    if not settings.TWILIO_AUTH_TOKEN:
        return False
    sig = request.headers.get("x-twilio-signature", "")
    if not sig:
        return False
    url = str(request.url)
    expected = _compute_twilio_signature(url, form_data, settings.TWILIO_AUTH_TOKEN)
    if hmac.compare_digest(expected, sig):
        return True
    if settings.TRUST_PROXY_HEADERS:
        proto = request.headers.get("x-forwarded-proto")
        if proto == "https" and url.startswith("http://"):
            https_url = "https://" + url[len("http://") :]
            expected_https = _compute_twilio_signature(https_url, form_data, settings.TWILIO_AUTH_TOKEN)
            if hmac.compare_digest(expected_https, sig):
                return True
    return False


@router.post("/incoming-call")
async def incoming_call(request: Request):
    form = await request.form()
    form_dict = {k: str(v) for k, v in form.items()}
    if not _is_valid_twilio_signature(request, form_dict):
        return _twiml_say("Unauthorized request.", status_code=403)

    to_number = form_dict.get("To", "")
    from_number = form_dict.get("From", "")
    direction = form_dict.get("Direction", "").lower()

    business_id: str | None = None
    qp_biz = request.query_params.get("business_id")
    if qp_biz:
        try:
            business_id = str(parse_uuid(qp_biz, "business_id"))
        except HTTPException:
            return _twiml_say("Invalid business configuration.", status_code=400)

    is_outbound = direction.startswith("outbound")
    caller_number = to_number if is_outbound else from_number
    biz_lookup_number = from_number if is_outbound else to_number

    if not business_id and biz_lookup_number:
        try:
            row = await fetch_one(
                "SELECT id FROM businesses WHERE phone_number = $1 LIMIT 1",
                biz_lookup_number,
            )
            if row:
                business_id = str(row["id"])
        except Exception as e:
            print(f"[Webhook] business lookup error: {e}")

    if not business_id:
        try:
            rows = await fetch_all(
                "SELECT id FROM businesses WHERE plan <> 'ephemeral_demo' LIMIT 2"
            )
            if len(rows) == 1:
                business_id = str(rows[0]["id"])
        except Exception:
            pass

    if not business_id:
        return _twiml_say("This number has not been configured. Goodbye.")

    host = normalize_host(settings.SERVER_HOST)
    if not host:
        return _twiml_say("Voice streaming host is not configured. Goodbye.")

    stream_url = quoteattr(f"wss://{host}/media-stream")
    biz_attr = quoteattr(business_id)
    caller_attr = quoteattr(caller_number)
    token, exp = sign_stream_token(business_id)
    token_param = (
        f'\n            <Parameter name="token" value={quoteattr(token)} />\n'
        f'            <Parameter name="exp" value={quoteattr(str(exp))} />'
        if token
        else ""
    )

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url={stream_url}>
            <Parameter name="business_id" value={biz_attr} />
            <Parameter name="caller_number" value={caller_attr} />{token_param}
        </Stream>
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")
