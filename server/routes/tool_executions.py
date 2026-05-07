"""
Tool execution history for agentic bots.

GET /api/projects/{project_id}/tool-executions?page=1&limit=20
  Returns paginated tool execution records with the tool name joined from workspace_tools.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/tool-executions",
    tags=["Tool Executions"],
)


class ToolExecutionOut(BaseModel):
    id: UUID
    project_id: UUID
    conversation_id: Optional[UUID]
    tool_id: Optional[UUID]
    tool_name: Optional[str]
    arguments: dict
    result: Optional[dict]
    status: str
    latency_ms: Optional[int]
    error: Optional[str]
    created_at: str


class ToolExecutionPage(BaseModel):
    items: list[ToolExecutionOut]
    total: int
    page: int
    limit: int


@router.get("", response_model=ToolExecutionPage)
async def list_tool_executions(
    project_id: UUID,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: TokenData = Depends(get_current_user),
) -> ToolExecutionPage:
    """Return paginated tool execution history for a project, with tool names."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")

    offset = (page - 1) * limit
    async with pool.acquire() as conn:
        total_row = await conn.fetchrow(
            "SELECT COUNT(*) AS n FROM tool_executions WHERE project_id = $1",
            project_id,
        )
        total = total_row["n"] if total_row else 0

        rows = await conn.fetch(
            """SELECT te.id, te.project_id, te.conversation_id, te.tool_id,
                      wt.name AS tool_name,
                      te.arguments, te.result, te.status,
                      te.latency_ms, te.error, te.created_at
               FROM tool_executions te
               LEFT JOIN workspace_tools wt ON wt.id = te.tool_id
               WHERE te.project_id = $1
               ORDER BY te.created_at DESC
               LIMIT $2 OFFSET $3""",
            project_id, limit, offset,
        )

    items: list[ToolExecutionOut] = []
    for r in rows:
        args = r["arguments"]
        if isinstance(args, str):
            args = json.loads(args)
        result = r["result"]
        if isinstance(result, str):
            result = json.loads(result)
        items.append(
            ToolExecutionOut(
                id=r["id"],
                project_id=r["project_id"],
                conversation_id=r["conversation_id"],
                tool_id=r["tool_id"],
                tool_name=r["tool_name"],
                arguments=args or {},
                result=result,
                status=r["status"] or "ok",
                latency_ms=r["latency_ms"],
                error=r["error"],
                created_at=r["created_at"].isoformat(),
            )
        )

    return ToolExecutionPage(items=items, total=total, page=page, limit=limit)
