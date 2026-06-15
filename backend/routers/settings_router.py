import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from services.auth import require_admin_api_key
from services.db import execute, fetch_one, is_zero_rows, parse_uuid

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_admin_api_key)],
)


class BusinessSettings(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    persona_name: str | None = Field(default=None, min_length=1, max_length=60)
    tone: str | None = Field(default=None, min_length=1, max_length=200)
    escalation_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone_number: str | None = Field(default=None, max_length=32)
    whatsapp_enabled: bool | None = None
    auto_scoring: bool | None = None


@router.get("/{business_id}")
async def get_settings(business_id: str):
    bid = str(parse_uuid(business_id, "business_id"))
    row = await fetch_one(
        """
        SELECT id, name, persona_name, tone, escalation_name, phone_number,
               plan, whatsapp_enabled, auto_scoring, created_at
        FROM businesses
        WHERE id = $1::uuid
        LIMIT 1
        """,
        bid,
    )
    if not row:
        raise HTTPException(404, "Business not found")
    return row


_NOT_NULL_FIELDS = ("name", "persona_name", "tone", "escalation_name", "whatsapp_enabled", "auto_scoring")


@router.put("/{business_id}")
async def update_settings(business_id: str, body: BusinessSettings):
    bid = str(parse_uuid(business_id, "business_id"))
    payload = body.model_dump(exclude_unset=True)
    null_fields = [k for k in _NOT_NULL_FIELDS if k in payload and payload[k] is None]
    if null_fields:
        raise HTTPException(422, f"Fields cannot be null: {', '.join(null_fields)}")
    if "phone_number" in payload and isinstance(payload["phone_number"], str):
        cleaned_phone = payload["phone_number"].strip()
        payload["phone_number"] = cleaned_phone or None
    if not payload:
        raise HTTPException(400, "No fields provided to update")

    assignments = ", ".join(f"{col} = ${idx + 1}" for idx, col in enumerate(payload))
    values = [*payload.values(), bid]
    try:
        status = await execute(
            f"UPDATE businesses SET {assignments} WHERE id = ${len(values)}::uuid",
            *values,
        )
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(409, "Phone number is already assigned to another business") from exc
    if is_zero_rows(status):
        raise HTTPException(404, "Business not found")
    return {"status": "updated"}
