from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from services.db import get_db

router = APIRouter(prefix="/api/settings", tags=["settings"])


class BusinessSettings(BaseModel):
    name: str
    persona_name: str
    tone: str
    escalation_name: str
    phone_number: str | None = None


@router.get("/{business_id}")
def get_settings(business_id: str):
    db = get_db()
    result = (
        db.table("businesses")
        .select("id, name, persona_name, tone, escalation_name, phone_number, plan, created_at")
        .eq("id", business_id)
        .single()
        .execute()
    )
    if not result.data:
        raise HTTPException(404, "Business not found")
    return result.data


@router.put("/{business_id}")
def update_settings(business_id: str, body: BusinessSettings):
    db = get_db()
    db.table("businesses").update(body.model_dump(exclude_none=True)).eq("id", business_id).execute()
    return {"status": "updated"}
