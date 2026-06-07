from datetime import datetime, timedelta, timezone
from fastapi import APIRouter
from services.db import get_db

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("")
def get_stats(business_id: str):
    db = get_db()
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = today - timedelta(days=7)

    total = (
        db.table("conversations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .execute()
    )

    today_calls = (
        db.table("conversations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .gte("created_at", today.isoformat())
        .execute()
    )

    week_calls = (
        db.table("conversations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .gte("created_at", week_ago.isoformat())
        .execute()
    )

    escalated = (
        db.table("conversations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .eq("status", "escalated")
        .gte("created_at", week_ago.isoformat())
        .execute()
    )

    open_escalations = (
        db.table("escalations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .eq("resolved", False)
        .execute()
    )

    completed_week = (
        db.table("conversations")
        .select("id", count="exact")
        .eq("business_id", business_id)
        .eq("status", "completed")
        .gte("created_at", week_ago.isoformat())
        .execute()
    )

    week_total = week_calls.count or 0
    completed = completed_week.count or 0
    resolution_rate = round((completed / week_total * 100) if week_total > 0 else 0)

    return {
        "calls_today": today_calls.count or 0,
        "calls_this_week": week_total,
        "calls_total": total.count or 0,
        "resolution_rate": resolution_rate,
        "escalated_this_week": escalated.count or 0,
        "open_escalations": open_escalations.count or 0,
    }
