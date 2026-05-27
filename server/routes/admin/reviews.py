"""Admin: reviews list + flag/resolve/note. Backed by the existing reviews table."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    get_admin_caller,
    require_roles,
)
from server.database import get_pool


router = APIRouter(prefix="/api/admin/reviews", tags=["admin-reviews"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def _shape(r) -> dict:
    return {
        "id": str(r["id"]),
        "user_id": str(r["user_id"]) if r["user_id"] else "",
        "business_name": r["business_name"] or r["email"] or "—",
        "rating": int(r["rating"]),
        "category": r["category"],
        "text": r["review_text"],
        "attachment_url": None,
        "status": r["status"] or "new",
        "admin_note": r["admin_note"],
        "created_at": _iso(r["created_at"]),
    }


_REVIEW_SELECT = """
SELECT
  r.id, r.user_id, r.rating, r.category, r.review_text,
  r.created_at,
  COALESCE(rs.status, 'new')   AS status,
  rs.admin_note                AS admin_note,
  u.email,
  COALESCE(pr.name, u.email)   AS business_name
FROM reviews r
LEFT JOIN users u ON u.id = r.user_id
LEFT JOIN LATERAL (
  SELECT name FROM projects p WHERE p.user_id = r.user_id
  ORDER BY created_at ASC LIMIT 1
) pr ON TRUE
LEFT JOIN review_status rs ON rs.review_id = r.id
"""


async def _ensure_status_table(conn) -> None:
    # Side-car table for admin moderation. Created lazily so existing
    # reviews table stays untouched. Idempotent.
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS review_status (
            review_id  UUID PRIMARY KEY REFERENCES reviews(id) ON DELETE CASCADE,
            status     TEXT NOT NULL DEFAULT 'new'
                        CHECK (status IN ('new','reviewed','resolved','flagged')),
            admin_note TEXT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


@router.get("")
async def list_reviews(
    _caller: AdminCaller = Depends(require_roles("support_admin", "analytics_admin")),
    rating: Optional[int] = Query(default=None, ge=1, le=5),
    category: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    where = ["1=1"]
    params: list = []
    if rating is not None:
        params.append(rating)
        where.append(f"r.rating = ${len(params)}")
    if category:
        params.append(category)
        where.append(f"r.category = ${len(params)}")
    if status:
        params.append(status)
        where.append(f"COALESCE(rs.status,'new') = ${len(params)}")

    params.append(limit)
    sql = f"{_REVIEW_SELECT} WHERE {' AND '.join(where)} ORDER BY r.created_at DESC LIMIT ${len(params)}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_status_table(conn)
        rows = await conn.fetch(sql, *params)
    return {"reviews": [_shape(r) for r in rows]}


class ReviewPatch(BaseModel):
    status: Optional[Literal["new", "reviewed", "resolved", "flagged"]] = None
    admin_note: Optional[str] = Field(default=None, max_length=4000)


@router.patch("/{review_id}")
async def update_review(
    review_id: UUID,
    body: ReviewPatch,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    if body.status is None and body.admin_note is None:
        raise HTTPException(400, "Nothing to update")

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_status_table(conn)
        await conn.execute(
            """INSERT INTO review_status (review_id, status, admin_note)
               VALUES ($1, COALESCE($2, 'new'), $3)
               ON CONFLICT (review_id) DO UPDATE SET
                 status     = COALESCE($2, review_status.status),
                 admin_note = COALESCE($3, review_status.admin_note),
                 updated_at = now()""",
            review_id, body.status, body.admin_note,
        )

    await audit_log(
        caller,
        action="Updated review",
        target_type="review",
        target_id=str(review_id),
        detail=body.model_dump_json(exclude_none=True),
    )
    return {"ok": True}
