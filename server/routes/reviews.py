"""Product feedback / reviews — one per user, editable.

Endpoints (all under /api/reviews):

  GET    /me        Fetch the current user's review (200 + payload, or 404).
  POST   /          Upsert. Same user reposting updates the existing row and
                    bumps updated_at; the row's ``id`` stays stable across
                    edits so admin dashboards can correlate history.
  DELETE /me        Withdraw a review.

The attachment column accepts an optional base64 data URL (e.g.
``data:image/png;base64,iVBORw...``). We cap it at ~2 MB at the API layer
because Postgres rows wider than ~8 kB go through TOAST anyway — anything
bigger should use a real file storage backend.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reviews", tags=["reviews"])

# 2 MB cap on the inline attachment payload (base64-encoded). Bigger
# screenshots should go through a real upload endpoint when we add one.
_MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024

# Whitelist of accepted attachment data-URL prefixes — keeps us from
# accidentally storing JavaScript or HTML blobs as "attachments".
_ALLOWED_ATTACHMENT_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/gif;base64,",
    "data:image/webp;base64,",
)

ReviewCategory = Literal["general", "feature", "bug", "billing", "other"]


class ReviewIn(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    category: ReviewCategory = "general"
    review_text: str = Field(..., min_length=1, max_length=4000)
    attachment: Optional[str] = Field(default=None, max_length=_MAX_ATTACHMENT_BYTES)

    @field_validator("review_text")
    @classmethod
    def _strip_text(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("review_text cannot be empty")
        return v

    @field_validator("attachment")
    @classmethod
    def _validate_attachment(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if not v.startswith(_ALLOWED_ATTACHMENT_PREFIXES):
            raise ValueError(
                "attachment must be a data: URL of an image "
                "(png, jpeg, gif, or webp)"
            )
        if len(v) > _MAX_ATTACHMENT_BYTES:
            raise ValueError(
                f"attachment too large; max {_MAX_ATTACHMENT_BYTES // 1024 // 1024} MB"
            )
        return v


class ReviewOut(BaseModel):
    id: UUID
    rating: int
    category: ReviewCategory
    review_text: str
    has_attachment: bool
    created_at: str
    updated_at: str


def _row_to_out(row) -> ReviewOut:
    def _iso(v) -> str:
        if isinstance(v, datetime):
            return v.isoformat()
        return str(v)
    return ReviewOut(
        id=row["id"],
        rating=int(row["rating"]),
        category=row["category"],
        review_text=row["review_text"],
        has_attachment=bool(row["attachment"]),
        created_at=_iso(row["created_at"]),
        updated_at=_iso(row["updated_at"]),
    )


@router.get("/me", response_model=ReviewOut)
async def get_my_review(
    current_user: TokenData = Depends(get_current_user),
) -> ReviewOut:
    """Return the current user's review, or 404 if they haven't submitted one."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, rating, category, review_text, attachment,
                      created_at, updated_at
               FROM reviews WHERE user_id = $1""",
            current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="No review yet")
    return _row_to_out(row)


@router.get("/me/attachment")
async def get_my_attachment(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Return the attachment data URL for the current user's review.

    Split from the main GET endpoint so the review listing/UI stays light;
    the attachment is fetched on demand when the user wants to view it.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT attachment FROM reviews WHERE user_id = $1",
            current_user.user_id,
        )
    if not row or not row["attachment"]:
        raise HTTPException(404, detail="No attachment")
    return {"attachment": row["attachment"]}


@router.post("", response_model=ReviewOut, status_code=200)
async def upsert_review(
    body: ReviewIn,
    current_user: TokenData = Depends(get_current_user),
) -> ReviewOut:
    """Insert or update the current user's review.

    Uses ON CONFLICT on the unique user_id index so resubmissions overwrite
    cleanly without two rows fighting for the slot.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO reviews
                   (user_id, rating, category, review_text, attachment)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (user_id) DO UPDATE
                   SET rating      = EXCLUDED.rating,
                       category    = EXCLUDED.category,
                       review_text = EXCLUDED.review_text,
                       attachment  = EXCLUDED.attachment,
                       updated_at  = now()
               RETURNING id, rating, category, review_text, attachment,
                         created_at, updated_at""",
            current_user.user_id,
            body.rating,
            body.category,
            body.review_text,
            body.attachment,
        )

    logger.info(
        "review submitted user=%s rating=%s category=%s",
        current_user.user_id, body.rating, body.category,
    )
    return _row_to_out(row)


@router.delete("/me", status_code=200)
async def delete_my_review(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM reviews WHERE user_id = $1",
            current_user.user_id,
        )
    return {"ok": True, "deleted": int(result.split()[-1])}
