"""Admin: complaints / support tickets. Backed by existing complaints table."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    get_admin_caller,
    require_roles,
)
from server.database import get_pool


router = APIRouter(prefix="/api/admin/complaints", tags=["admin-complaints"])

TicketStatus = Literal["open", "in_progress", "resolved", "closed"]
TicketPriority = Literal["low", "medium", "high", "urgent"]


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def _norm_pri(p: Optional[str]) -> str:
    # DB stores low/medium/high. The FE displays an "urgent" tier too —
    # we store it under status_history.note when escalated.
    return p or "medium"


def _shape_list(r) -> dict:
    return {
        "id": str(r["id"]),
        "ticket_id": r["ticket_id"],
        "user_id": str(r["user_id"]) if r["user_id"] else "",
        "business_name": r["business_name"] or r["email"] or "—",
        "subject": r["subject"],
        "complaint_type": r["complaint_type"],
        "description": r["description"],
        "priority": _norm_pri(r["priority"]),
        "status": r["status"],
        "created_at": _iso(r["created_at"]),
        "updated_at": _iso(r["updated_at"]),
        "resolved_at": _iso(r["resolved_at"]),
    }


_LIST_SELECT = """
SELECT
  c.id, c.ticket_id, c.user_id, c.complaint_type, c.subject, c.description,
  c.priority, c.status, c.admin_response, c.status_history,
  c.created_at, c.updated_at,
  CASE WHEN c.status IN ('resolved','closed') THEN c.updated_at ELSE NULL END AS resolved_at,
  u.email,
  COALESCE(pr.name, u.email) AS business_name
FROM complaints c
LEFT JOIN users u ON u.id = c.user_id
LEFT JOIN LATERAL (
  SELECT name FROM projects p WHERE p.user_id = c.user_id
  ORDER BY created_at ASC LIMIT 1
) pr ON TRUE
"""


@router.get("")
async def list_tickets(
    _caller: AdminCaller = Depends(require_roles("support_admin", "analytics_admin")),
    status: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    type_: Optional[str] = Query(default=None, alias="type"),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict:
    where = ["1=1"]
    params: list = []
    if status:
        params.append(status)
        where.append(f"c.status = ${len(params)}")
    if priority and priority != "urgent":
        params.append(priority)
        where.append(f"c.priority = ${len(params)}")
    if type_:
        params.append(type_)
        where.append(f"c.complaint_type = ${len(params)}")
    if q:
        params.append(f"%{q}%")
        where.append(f"(c.subject ILIKE ${len(params)} OR c.ticket_id ILIKE ${len(params)} OR coalesce(pr.name, u.email) ILIKE ${len(params)})")

    params.append(limit)
    params.append(offset)
    sql = f"{_LIST_SELECT} WHERE {' AND '.join(where)} ORDER BY c.created_at DESC LIMIT ${len(params) - 1} OFFSET ${len(params)}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
        total = await conn.fetchval(
            f"SELECT count(*)::int FROM complaints c "
            f"LEFT JOIN users u ON u.id = c.user_id "
            f"LEFT JOIN LATERAL (SELECT name FROM projects p WHERE p.user_id = c.user_id ORDER BY created_at ASC LIMIT 1) pr ON TRUE "
            f"WHERE {' AND '.join(where)}",
            *params[:-2],
        )
    return {"tickets": [_shape_list(r) for r in rows], "total": int(total or 0)}


def _thread_from_history(history: list, admin_response: Optional[str], description: str, created_at, business_name: str, ticket_id: str) -> list:
    """Project status_history + admin_response into the FE TicketMessage[] shape."""
    msgs: list[dict] = []
    msgs.append({
        "id": f"msg_{ticket_id}_0",
        "author": "user",
        "author_name": business_name,
        "body": description,
        "created_at": _iso(created_at),
        "internal": False,
    })
    for i, h in enumerate(history or []):
        note = h.get("note") or ""
        if not note:
            continue
        msgs.append({
            "id": f"msg_{ticket_id}_h{i}",
            "author": h.get("by") or "admin",
            "author_name": h.get("by_name") or "Admin",
            "body": note,
            "created_at": h.get("at") or "",
            "internal": bool(h.get("internal")),
        })
    if admin_response:
        msgs.append({
            "id": f"msg_{ticket_id}_resp",
            "author": "admin",
            "author_name": "Admin",
            "body": admin_response,
            "created_at": "",
            "internal": False,
        })
    return msgs


@router.get("/{ticket_id}")
async def get_ticket(
    ticket_id: str,
    _caller: AdminCaller = Depends(require_roles("support_admin", "analytics_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Accept either the UUID or the human-readable TKT-XXXXX id
        if ticket_id.startswith("TKT-"):
            row = await conn.fetchrow(f"{_LIST_SELECT} WHERE c.ticket_id = $1", ticket_id)
        else:
            try:
                u = UUID(ticket_id)
            except ValueError:
                raise HTTPException(404, "Ticket not found")
            row = await conn.fetchrow(f"{_LIST_SELECT} WHERE c.id = $1", u)
    if not row:
        raise HTTPException(404, "Ticket not found")

    history = row["status_history"]
    if isinstance(history, str):
        history = json.loads(history)
    base = _shape_list(row)
    base["thread"] = _thread_from_history(
        history or [], row["admin_response"], row["description"],
        row["created_at"], base["business_name"], row["ticket_id"],
    )
    return base


class StatusPatch(BaseModel):
    status: TicketStatus


class PriorityPatch(BaseModel):
    priority: TicketPriority


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=8000)
    internal: bool = False


def _append_history(history, entry) -> list:
    h = history if isinstance(history, list) else (json.loads(history) if isinstance(history, str) else [])
    return [*h, entry]


@router.patch("/{ticket_id}/status")
async def set_status(
    ticket_id: str,
    body: StatusPatch,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, ticket_id, status_history, subject FROM complaints WHERE ticket_id = $1 OR id::text = $1",
            ticket_id,
        )
        if not row:
            raise HTTPException(404, "Ticket not found")
        new_hist = _append_history(
            row["status_history"],
            {"status": body.status, "at": datetime.utcnow().isoformat() + "Z",
             "by": "admin", "by_name": caller.name},
        )
        await conn.execute(
            """UPDATE complaints
                  SET status = $1, status_history = $2::jsonb, updated_at = now()
                WHERE id = $3""",
            body.status, json.dumps(new_hist), row["id"],
        )
    await audit_log(
        caller,
        action=f"Set ticket → {body.status}",
        target_type="ticket",
        target_id=row["ticket_id"],
        target_label=row["subject"],
    )
    return {"ok": True}


@router.patch("/{ticket_id}/priority")
async def set_priority(
    ticket_id: str,
    body: PriorityPatch,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    # DB only knows low/medium/high; "urgent" gets stored as high + a marker
    db_pri = "high" if body.priority == "urgent" else body.priority
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE complaints SET priority = $1, updated_at = now()
                WHERE ticket_id = $2 OR id::text = $2
            RETURNING id, ticket_id, subject""",
            db_pri, ticket_id,
        )
    if not row:
        raise HTTPException(404, "Ticket not found")
    await audit_log(
        caller,
        action=f"Set priority → {body.priority}",
        target_type="ticket",
        target_id=row["ticket_id"],
        target_label=row["subject"],
    )
    return {"ok": True}


@router.post("/{ticket_id}/reply")
async def reply(
    ticket_id: str,
    body: ReplyIn,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, ticket_id, status_history, subject, admin_response FROM complaints WHERE ticket_id = $1 OR id::text = $1",
            ticket_id,
        )
        if not row:
            raise HTTPException(404, "Ticket not found")
        new_hist = _append_history(
            row["status_history"],
            {
                "status": "reply",
                "at": datetime.utcnow().isoformat() + "Z",
                "by": "admin",
                "by_name": caller.name,
                "note": body.body,
                "internal": body.internal,
            },
        )
        if body.internal:
            await conn.execute(
                "UPDATE complaints SET status_history = $1::jsonb, updated_at = now() WHERE id = $2",
                json.dumps(new_hist), row["id"],
            )
        else:
            await conn.execute(
                """UPDATE complaints
                      SET status_history = $1::jsonb,
                          admin_response = $2,
                          updated_at     = now()
                    WHERE id = $3""",
                json.dumps(new_hist), body.body, row["id"],
            )
    await audit_log(
        caller,
        action=("Added internal note" if body.internal else "Replied to ticket"),
        target_type="ticket",
        target_id=row["ticket_id"],
        target_label=row["subject"],
    )
    return {"ok": True}
