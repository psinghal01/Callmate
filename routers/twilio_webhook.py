from fastapi import APIRouter, Request, Response
from services.db import get_db
from config import settings

router = APIRouter()


@router.post("/incoming-call")
async def incoming_call(request: Request):
    form = await request.form()
    to_number = str(form.get("To", ""))
    caller_number = str(form.get("From", ""))

    # Look up which business owns this Twilio number.
    # Plain select (not .single()) so a no-match returns [] instead of throwing.
    db = get_db()
    business_id = None
    try:
        result = (
            db.table("businesses")
            .select("id")
            .eq("phone_number", to_number)
            .limit(1)
            .execute()
        )
        if result.data:
            business_id = result.data[0]["id"]
    except Exception as e:
        print(f"[Webhook] business lookup error: {e}")

    # Fallback: if the called number isn't mapped but exactly one business
    # exists, use it (keeps testing working when the Twilio number changes)
    if not business_id:
        try:
            all_biz = db.table("businesses").select("id").limit(2).execute()
            if all_biz.data and len(all_biz.data) == 1:
                business_id = all_biz.data[0]["id"]
                print(f"[Webhook] '{to_number}' unmapped — using sole business {business_id}")
        except Exception:
            pass

    if not business_id:
        print(f"[Webhook] no business for number '{to_number}' — rejecting")
        twiml = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>This number has not been configured. Goodbye.</Say>
</Response>"""
        return Response(content=twiml, media_type="application/xml")

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="wss://{settings.SERVER_HOST}/media-stream">
            <Parameter name="business_id" value="{business_id}" />
            <Parameter name="caller_number" value="{caller_number}" />
        </Stream>
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")
