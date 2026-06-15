from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Query
from services.auth import require_admin_api_key
from services.db import fetch_all, fetch_one, fetch_val, parse_uuid

router = APIRouter(
    prefix="/api/stats",
    tags=["stats"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.get("")
async def get_stats(business_id: str):
    bid = str(parse_uuid(business_id, "business_id"))
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = today - timedelta(days=7)

    row = await fetch_one(
        """
        SELECT
            COUNT(*) AS calls_total,
            COUNT(*) FILTER (WHERE created_at >= $2) AS calls_today,
            COUNT(*) FILTER (WHERE created_at >= $3) AS calls_this_week,
            COUNT(*) FILTER (WHERE status = 'escalated' AND created_at >= $3) AS escalated_this_week,
            COUNT(*) FILTER (WHERE status = 'completed' AND created_at >= $3) AS completed_week
        FROM conversations
        WHERE business_id = $1::uuid
        """,
        bid,
        today,
        week_ago,
    )

    open_escalations = await fetch_val(
        "SELECT COUNT(*) FROM escalations WHERE business_id = $1::uuid AND resolved = FALSE",
        bid,
    )

    week_total = (row["calls_this_week"] if row else 0) or 0
    completed = (row["completed_week"] if row else 0) or 0
    resolution_rate = round((completed / week_total * 100) if week_total > 0 else 0)

    return {
        "calls_today": (row["calls_today"] if row else 0) or 0,
        "calls_this_week": week_total,
        "calls_total": (row["calls_total"] if row else 0) or 0,
        "resolution_rate": resolution_rate,
        "escalated_this_week": (row["escalated_this_week"] if row else 0) or 0,
        "open_escalations": open_escalations or 0,
    }


@router.get("/evals")
async def list_evals(business_id: str, limit: int = Query(20, ge=1, le=100)):
    bid = str(parse_uuid(business_id, "business_id"))
    return await fetch_all(
        """
        SELECT id, conversation_id, query, relevance_score, groundedness_score, reason, created_at
        FROM evals
        WHERE business_id = $1::uuid
        ORDER BY created_at DESC
        LIMIT $2
        """,
        bid,
        limit,
    )
