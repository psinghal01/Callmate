from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from services.auth import require_admin_api_key
from services.call_service import initiate_outbound_call
from services.db import execute, fetch_all, is_zero_rows, parse_uuid

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    dependencies=[Depends(require_admin_api_key)],
)


class OutboundCallRequest(BaseModel):
    business_id: str
    to_number: str


@router.get("")
async def list_conversations(business_id: str, limit: int = Query(50, ge=1, le=200)):
    bid = str(parse_uuid(business_id, "business_id"))
    return await fetch_all(
        """
        SELECT id, call_sid, caller_number, direction, status, duration_seconds,
               lead_score, lead_tier, followup_sent, created_at, ended_at
        FROM conversations
        WHERE business_id = $1::uuid
        ORDER BY created_at DESC
        LIMIT $2
        """,
        bid,
        limit,
    )


@router.post("/outbound", status_code=201)
async def create_outbound_call(body: OutboundCallRequest):
    bid = str(parse_uuid(body.business_id, "business_id"))
    return await initiate_outbound_call(bid, body.to_number)


@router.get("/{conversation_id}/messages")
async def get_messages(conversation_id: str):
    cid = str(parse_uuid(conversation_id, "conversation_id"))
    return await fetch_all(
        """
        SELECT id, role, content, created_at
        FROM messages
        WHERE conversation_id = $1::uuid
        ORDER BY created_at ASC
        """,
        cid,
    )


@router.get("/escalations")
async def list_escalations(business_id: str, resolved: bool = False):
    bid = str(parse_uuid(business_id, "business_id"))
    return await fetch_all(
        """
        SELECT id, conversation_id, reason, caller_number, resolved, created_at
        FROM escalations
        WHERE business_id = $1::uuid AND resolved = $2
        ORDER BY created_at DESC
        """,
        bid,
        resolved,
    )


@router.patch("/escalations/{escalation_id}/resolve")
async def resolve_escalation(escalation_id: str):
    eid = str(parse_uuid(escalation_id, "escalation_id"))
    status = await execute("UPDATE escalations SET resolved = TRUE WHERE id = $1::uuid", eid)
    if is_zero_rows(status):
        raise HTTPException(404, "Escalation not found")
    return {"status": "resolved"}
