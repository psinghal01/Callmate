from fastapi import APIRouter, Request, Response
from services.db import get_db
from config import settings

router = APIRouter()


@router.post("/incoming-call")
async def incoming_call(request: Request):
    form = await request.form()
    to_number = str(form.get("To", ""))
    caller_number = str(form.get("From", ""))

    # Look up which business owns this Twilio number
    db = get_db()
    result = (
        db.table("businesses")
        .select("id")
        .eq("phone_number", to_number)
        .single()
        .execute()
    )

    if not result.data:
        twiml = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>This number has not been configured. Goodbye.</Say>
</Response>"""
        return Response(content=twiml, media_type="application/xml")

    business_id = result.data["id"]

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
