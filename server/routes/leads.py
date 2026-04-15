"""
Leads: contact information captured via AI function calling.
GET  /api/projects/{project_id}/leads          — list leads (paginated, searchable)
GET  /api/projects/{project_id}/leads/export   — CSV export
"""
from __future__ import annotations

import csv
import io
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool

router = APIRouter(prefix="/api/projects", tags=["leads"])


class LeadOut(BaseModel):
    id: UUID
    session_id: UUID | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    intent: str | None = None
    created_at: str


class LeadsResponse(BaseModel):
    leads: list[LeadOut]
    total: int
    with_email: int = 0
    with_company: int = 0


@router.get("/{project_id}/leads", response_model=LeadsResponse)
async def list_leads(
    project_id: UUID,
    limit: int = 50,
    offset: int = 0,
    search: str = "",
    current_user: TokenData = Depends(get_current_user),
) -> LeadsResponse:
    """List captured leads for a project, newest first. Supports search across name/email/company."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")

        if search.strip():
            s = f"%{search.strip()}%"
            rows = await conn.fetch(
                """SELECT id, session_id, name, email, phone, company, intent, created_at
                   FROM leads
                   WHERE project_id = $1
                     AND (name ILIKE $4 OR email ILIKE $4 OR company ILIKE $4)
                   ORDER BY created_at DESC LIMIT $2 OFFSET $3""",
                project_id, limit, offset, s,
            )
            total_row = await conn.fetchrow(
                """SELECT COUNT(*) AS c FROM leads
                   WHERE project_id = $1
                     AND (name ILIKE $2 OR email ILIKE $2 OR company ILIKE $2)""",
                project_id, s,
            )
        else:
            rows = await conn.fetch(
                """SELECT id, session_id, name, email, phone, company, intent, created_at
                   FROM leads
                   WHERE project_id = $1
                   ORDER BY created_at DESC LIMIT $2 OFFSET $3""",
                project_id, limit, offset,
            )
            total_row = await conn.fetchrow(
                "SELECT COUNT(*) AS c FROM leads WHERE project_id = $1", project_id
            )

        agg_row = await conn.fetchrow(
            """SELECT
                COUNT(*) FILTER (WHERE email IS NOT NULL AND email != '') AS with_email,
                COUNT(*) FILTER (WHERE company IS NOT NULL AND company != '') AS with_company
               FROM leads WHERE project_id = $1""",
            project_id,
        )

    leads = [
        LeadOut(
            id=r["id"],
            session_id=r["session_id"],
            name=r["name"],
            email=r["email"],
            phone=r["phone"],
            company=r["company"],
            intent=r["intent"],
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]
    return LeadsResponse(
        leads=leads,
        total=int(total_row["c"]),
        with_email=int(agg_row["with_email"] or 0),
        with_company=int(agg_row["with_company"] or 0),
    )


@router.get("/{project_id}/leads/export")
async def export_leads(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
):
    """Download all leads for a project as a CSV file."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")

        rows = await conn.fetch(
            """SELECT name, email, phone, company, intent, created_at
               FROM leads WHERE project_id = $1 ORDER BY created_at DESC""",
            project_id,
        )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Name", "Email", "Phone", "Company", "Intent", "Captured At"])
    for r in rows:
        writer.writerow([
            r["name"]    or "",
            r["email"]   or "",
            r["phone"]   or "",
            r["company"] or "",
            r["intent"]  or "",
            r["created_at"].isoformat(),
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=leads-{project_id}.csv"},
    )
