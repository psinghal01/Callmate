from fastapi import APIRouter
from services.db import get_db

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("")
def list_conversations(business_id: str, limit: int = 50):
    db = get_db()
    result = (
        db.table("conversations")
        .select("id, call_sid, caller_number, status, duration_seconds, created_at, ended_at")
        .eq("business_id", business_id)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return result.data


@router.get("/{conversation_id}/messages")
def get_messages(conversation_id: str):
    db = get_db()
    result = (
        db.table("messages")
        .select("id, role, content, created_at")
        .eq("conversation_id", conversation_id)
        .order("created_at")
        .execute()
    )
    return result.data


@router.get("/escalations")
def list_escalations(business_id: str, resolved: bool = False):
    db = get_db()
    result = (
        db.table("escalations")
        .select("id, conversation_id, reason, caller_number, resolved, created_at")
        .eq("business_id", business_id)
        .eq("resolved", resolved)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


@router.patch("/escalations/{escalation_id}/resolve")
def resolve_escalation(escalation_id: str):
    db = get_db()
    db.table("escalations").update({"resolved": True}).eq("id", escalation_id).execute()
    return {"status": "resolved"}
