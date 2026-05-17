"""
Workspace tool management for agentic bots.

All routes are scoped under /api/projects/{project_id}/tools and require
the caller to own or be an active member of the project.

GET    /                  — list tools
POST   /                  — create tool
PATCH  /{tool_id}         — update fields
DELETE /{tool_id}         — hard delete
POST   /import-openapi    — parse OpenAPI spec (url or raw YAML) and bulk-create tools
POST   /{tool_id}/test    — dry-run execute the tool with provided arguments (10/min per project)
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.middleware.rate_limit import SlidingWindowLimiter
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/tools",
    tags=["Workspace Tools"],
)

# Per-project rate limit for the /test endpoint
_test_limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:tool-test")

_ALLOWED_KINDS = {"http", "openapi", "builtin"}


# ── Auth helper ────────────────────────────────────────────────────────────────

async def _require_manage(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


# ── Schema validation helper ───────────────────────────────────────────────────

def _validate_json_schema(schema: dict) -> None:
    """Raise HTTPException 422 if *schema* is not a valid JSON Schema draft.

    jsonschema is an optional dep — if not installed (e.g. minimal CI image
    without the agentic extras), we skip validation rather than 500.
    """
    try:
        import jsonschema as _js
    except ImportError:
        return  # validation disabled; route still works
    try:
        _js.Draft7Validator.check_schema(schema)
    except _js.SchemaError as exc:
        raise HTTPException(422, detail=f"input_schema is not valid JSON Schema: {exc.message}")
    except Exception as exc:
        raise HTTPException(422, detail=f"input_schema validation error: {exc}")


# ── Pydantic models ────────────────────────────────────────────────────────────

class ToolIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    kind: str = Field(..., pattern="^(http|openapi|builtin)$")
    spec: dict = Field(default_factory=dict)
    input_schema: dict = Field(default_factory=lambda: {"type": "object", "properties": {}})
    requires_confirmation: bool = False
    is_destructive: bool = False
    enabled: bool = True
    timeout_ms: int = Field(default=15000, ge=1000, le=60000)


class ToolUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    spec: Optional[dict] = None
    input_schema: Optional[dict] = None
    requires_confirmation: Optional[bool] = None
    is_destructive: Optional[bool] = None
    enabled: Optional[bool] = None
    timeout_ms: Optional[int] = Field(default=None, ge=1000, le=60000)


class ToolOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    description: Optional[str]
    kind: str
    spec: dict
    input_schema: dict
    requires_confirmation: bool
    is_destructive: bool
    enabled: bool
    created_at: str
    timeout_ms: int
    circuit_state: str  # "closed" | "open" | "half_open" — derived from in-memory breaker


class ToolStats(BaseModel):
    tool_id: UUID
    calls_count: int
    success_rate: Optional[float]   # 0.0–100.0; None when no calls in window
    p50_latency_ms: Optional[int]
    p95_latency_ms: Optional[int]
    last_error_message: Optional[str]
    last_error_at: Optional[str]


class ToolExecutionItem(BaseModel):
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


class OpenAPIImportIn(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2000)
    raw_yaml: Optional[str] = Field(default=None, max_length=500_000)
    auth_ref: Optional[str] = Field(default=None, max_length=128)


class ParseCurlIn(BaseModel):
    curl_text: str = Field(..., min_length=4, max_length=10_000)


class ParseCurlOut(BaseModel):
    name: str
    description: str
    kind: str
    spec: dict
    input_schema: dict
    requires_confirmation: bool
    is_destructive: bool
    enabled: bool
    timeout_ms: int


class TestIn(BaseModel):
    arguments: dict = Field(default_factory=dict)


# ── Row serialiser ─────────────────────────────────────────────────────────────

def _row_to_out(r) -> ToolOut:
    from server.tools.circuit_breaker import get_state as _cb_state
    spec = r["spec"]
    if isinstance(spec, str):
        spec = json.loads(spec)
    schema = r["input_schema"]
    if isinstance(schema, str):
        schema = json.loads(schema)
    return ToolOut(
        id=r["id"],
        project_id=r["project_id"],
        name=r["name"],
        description=r["description"],
        kind=r["kind"],
        spec=spec or {},
        input_schema=schema or {"type": "object", "properties": {}},
        requires_confirmation=bool(r["requires_confirmation"]),
        is_destructive=bool(r.get("is_destructive") or False),
        enabled=bool(r["enabled"]),
        created_at=r["created_at"].isoformat() if r["created_at"] else "",
        timeout_ms=int(r.get("timeout_ms") or 15000),
        circuit_state=_cb_state(r["project_id"], r["id"]),
    )


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=list[ToolOut])
async def list_tools(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[ToolOut]:
    """List all workspace tools for a project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, project_id, name, description, kind, spec, input_schema,
                      requires_confirmation, is_destructive, enabled, created_at, timeout_ms
               FROM workspace_tools
               WHERE project_id = $1
               ORDER BY created_at ASC""",
            project_id,
        )
    return [_row_to_out(r) for r in rows]


@router.post("", response_model=ToolOut, status_code=201)
async def create_tool(
    project_id: UUID,
    body: ToolIn,
    current_user: TokenData = Depends(get_current_user),
) -> ToolOut:
    """Create a new workspace tool."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    _validate_json_schema(body.input_schema)

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """INSERT INTO workspace_tools
                       (project_id, name, description, kind, spec, input_schema,
                        requires_confirmation, is_destructive, enabled, timeout_ms)
                   VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7, $8, $9, $10)
                   RETURNING id, project_id, name, description, kind, spec, input_schema,
                             requires_confirmation, is_destructive, enabled, created_at, timeout_ms""",
                project_id,
                body.name,
                body.description,
                body.kind,
                json.dumps(body.spec),
                json.dumps(body.input_schema),
                body.requires_confirmation,
                body.is_destructive,
                body.enabled,
                body.timeout_ms,
            )
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(409, detail=f"A tool named {body.name!r} already exists in this project")
        raise HTTPException(500, detail="Failed to create tool")
    from server.analytics import log_event
    log_event("tool_registered", {"tool_name": body.name, "kind": body.kind, "project_id": str(project_id)})
    return _row_to_out(row)


@router.patch("/{tool_id}", response_model=ToolOut)
async def update_tool(
    project_id: UUID,
    tool_id: UUID,
    body: ToolUpdate,
    current_user: TokenData = Depends(get_current_user),
) -> ToolOut:
    """Update one or more fields of a workspace tool."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    if body.input_schema is not None:
        _validate_json_schema(body.input_schema)

    # Build SET clause only for provided fields
    updates: list[str] = []
    values: list[Any] = []
    idx = 1

    def _add(col: str, val: Any, as_json: bool = False) -> None:
        nonlocal idx
        updates.append(f"{col} = ${idx}" + ("::jsonb" if as_json else ""))
        values.append(json.dumps(val) if as_json else val)
        idx += 1

    if body.name is not None:
        _add("name", body.name)
    if body.description is not None:
        _add("description", body.description)
    if body.spec is not None:
        _add("spec", body.spec, as_json=True)
    if body.input_schema is not None:
        _add("input_schema", body.input_schema, as_json=True)
    if body.requires_confirmation is not None:
        _add("requires_confirmation", body.requires_confirmation)
    if body.is_destructive is not None:
        _add("is_destructive", body.is_destructive)
    if body.enabled is not None:
        _add("enabled", body.enabled)
    if body.timeout_ms is not None:
        _add("timeout_ms", body.timeout_ms)

    if not updates:
        raise HTTPException(400, detail="No fields to update")

    values.extend([project_id, tool_id])
    p_proj = idx
    p_tool = idx + 1
    sql = f"""UPDATE workspace_tools SET {', '.join(updates)}
              WHERE project_id = ${p_proj} AND id = ${p_tool}
              RETURNING id, project_id, name, description, kind, spec, input_schema,
                        requires_confirmation, is_destructive, enabled, created_at, timeout_ms"""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *values)
    if not row:
        raise HTTPException(404, detail="Tool not found")
    return _row_to_out(row)


@router.delete("/{tool_id}", status_code=204, response_class=Response)
async def delete_tool(
    project_id: UUID,
    tool_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Hard-delete a workspace tool and its execution history."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM workspace_tools WHERE project_id = $1 AND id = $2",
            project_id, tool_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Tool not found")
    return Response(status_code=204)


# ── Stats endpoint ─────────────────────────────────────────────────────────────

@router.get("/stats", response_model=list[ToolStats])
async def get_tool_stats(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[ToolStats]:
    """
    Return per-tool metrics aggregated over the last 7 days.

    Metrics: calls_count, success_rate (0-100), p50/p95 latency in ms,
    last_error_message, last_error_at.  Tools with zero activity in the
    window are omitted.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            WITH recent AS (
                SELECT tool_id, status, latency_ms, error, created_at
                FROM tool_executions
                WHERE project_id = $1
                  AND created_at > now() - INTERVAL '7 days'
                  AND tool_id IS NOT NULL
            ),
            last_errors AS (
                SELECT DISTINCT ON (tool_id)
                    tool_id,
                    error         AS last_error_message,
                    created_at    AS last_error_at
                FROM recent
                WHERE status != 'ok'
                ORDER BY tool_id, created_at DESC
            )
            SELECT
                r.tool_id,
                COUNT(*)::int AS calls_count,
                ROUND(
                    100.0 * COUNT(*) FILTER (WHERE r.status = 'ok')
                    / NULLIF(COUNT(*), 0),
                1)::float AS success_rate,
                PERCENTILE_CONT(0.5) WITHIN GROUP
                    (ORDER BY r.latency_ms)::bigint AS p50_latency_ms,
                PERCENTILE_CONT(0.95) WITHIN GROUP
                    (ORDER BY r.latency_ms)::bigint AS p95_latency_ms,
                le.last_error_at,
                le.last_error_message
            FROM recent r
            LEFT JOIN last_errors le ON le.tool_id = r.tool_id
            GROUP BY r.tool_id, le.last_error_at, le.last_error_message
            """,
            project_id,
        )

    result: list[ToolStats] = []
    for r in rows:
        result.append(ToolStats(
            tool_id=r["tool_id"],
            calls_count=r["calls_count"],
            success_rate=float(r["success_rate"]) if r["success_rate"] is not None else None,
            p50_latency_ms=int(r["p50_latency_ms"]) if r["p50_latency_ms"] is not None else None,
            p95_latency_ms=int(r["p95_latency_ms"]) if r["p95_latency_ms"] is not None else None,
            last_error_message=r["last_error_message"],
            last_error_at=r["last_error_at"].isoformat() if r["last_error_at"] else None,
        ))
    return result


# ── Per-tool execution history ──────────────────────────────────────────────────

@router.get("/{tool_id}/executions", response_model=list[ToolExecutionItem])
async def list_tool_executions(
    project_id: UUID,
    tool_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[ToolExecutionItem]:
    """Return the last 20 executions for a single workspace tool."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT te.id, te.project_id, te.conversation_id, te.tool_id,
                      wt.name AS tool_name,
                      te.arguments, te.result, te.status,
                      te.latency_ms, te.error, te.created_at
               FROM tool_executions te
               LEFT JOIN workspace_tools wt ON wt.id = te.tool_id
               WHERE te.project_id = $1 AND te.tool_id = $2
               ORDER BY te.created_at DESC
               LIMIT 20""",
            project_id, tool_id,
        )

    items: list[ToolExecutionItem] = []
    for r in rows:
        args = r["arguments"]
        if isinstance(args, str):
            args = json.loads(args)
        res = r["result"]
        if isinstance(res, str):
            res = json.loads(res)
        items.append(ToolExecutionItem(
            id=r["id"],
            project_id=r["project_id"],
            conversation_id=r["conversation_id"],
            tool_id=r["tool_id"],
            tool_name=r["tool_name"],
            arguments=args or {},
            result=res,
            status=r["status"] or "ok",
            latency_ms=r["latency_ms"],
            error=r["error"],
            created_at=r["created_at"].isoformat(),
        ))
    return items


# ── OpenAPI import ─────────────────────────────────────────────────────────────

def _safe_name(method: str, path: str) -> str:
    """Generate a stable tool name from an HTTP method + path when operationId is absent."""
    safe_path = re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")
    return f"{method.lower()}_{safe_path}"


def _build_input_schema_from_operation(operation: dict) -> dict:
    """Derive a JSON Schema from OpenAPI operation parameters + requestBody."""
    properties: dict = {}
    required: list[str] = []

    for param in operation.get("parameters", []):
        name = param.get("name", "")
        if not name:
            continue
        loc = param.get("in", "")
        param_schema = dict(param.get("schema") or {"type": "string"})
        if param.get("description"):
            param_schema["description"] = param["description"]
        if loc == "path":
            properties[name] = param_schema
            required.append(name)
        elif loc == "query":
            properties[name] = param_schema
            if param.get("required"):
                required.append(name)

    request_body = operation.get("requestBody") or {}
    body_content = request_body.get("content") or {}
    json_content = body_content.get("application/json") or {}
    body_schema = json_content.get("schema") or {}

    if body_schema.get("properties"):
        properties.update(body_schema["properties"])
        for req_field in body_schema.get("required") or []:
            if req_field not in required:
                required.append(req_field)
    elif body_schema and body_schema.get("type") != "object":
        properties["body"] = body_schema
        if request_body.get("required"):
            required.append("body")

    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(dict.fromkeys(required))
    return schema


@router.post("/import-openapi", response_model=list[ToolOut], status_code=201)
async def import_openapi(
    project_id: UUID,
    body: OpenAPIImportIn,
    current_user: TokenData = Depends(get_current_user),
) -> list[ToolOut]:
    """
    Parse an OpenAPI 3.x spec (from URL or raw YAML/JSON) and create one
    workspace_tool per operation. Returns the list of created tools.
    """
    if not body.url and not body.raw_yaml:
        raise HTTPException(400, detail="Provide either 'url' or 'raw_yaml'")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    # ── Fetch / parse spec ─────────────────────────────────────────────────────
    raw_text: str
    if body.url:
        from server.tools.safe_http import SafeHTTPError, safe_request
        try:
            resp = await safe_request(
                "GET",
                body.url,
                timeout=15.0,
                follow_redirects=True,
                max_body_bytes=2 * 1024 * 1024,  # 2 MB cap for spec
            )
            resp.raise_for_status()
            raw_text = resp.text
        except SafeHTTPError as exc:
            raise HTTPException(422, detail=f"URL blocked: {exc}")
        except httpx.HTTPError as exc:
            raise HTTPException(422, detail=f"Failed to fetch OpenAPI spec from URL: {exc}")
    else:
        raw_text = body.raw_yaml  # type: ignore[assignment]

    try:
        import yaml
        spec_dict: dict = yaml.safe_load(raw_text)
    except Exception as exc:
        raise HTTPException(422, detail=f"Failed to parse spec as YAML/JSON: {exc}")

    if not isinstance(spec_dict, dict):
        raise HTTPException(422, detail="OpenAPI spec must be a YAML/JSON object")

    # ── Validate spec ──────────────────────────────────────────────────────────
    try:
        from openapi_spec_validator import validate as _validate_openapi
        _validate_openapi(spec_dict)
    except Exception as exc:
        raise HTTPException(422, detail=f"Invalid OpenAPI spec: {exc}")

    # ── Extract base URL ───────────────────────────────────────────────────────
    servers = spec_dict.get("servers") or []
    base_url = servers[0].get("url", "") if servers else ""
    base_url = base_url.rstrip("/")

    # ── Enumerate operations ───────────────────────────────────────────────────
    paths: dict = spec_dict.get("paths") or {}
    created: list[ToolOut] = []

    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        # Merge path-level parameters into each operation
        path_params = path_item.get("parameters") or []

        for method in ("get", "post", "put", "patch", "delete", "head", "options"):
            operation = path_item.get(method)
            if not isinstance(operation, dict):
                continue

            op_id = operation.get("operationId") or _safe_name(method, path)
            description = (
                operation.get("summary") or operation.get("description") or ""
            )[:1000]

            # Merge path-level params under operation params
            op_params = list(path_params) + list(operation.get("parameters") or [])
            operation_with_merged = {**operation, "parameters": op_params}

            url_template = f"{base_url}{path}"
            tool_spec: dict = {
                "method": method.upper(),
                "url_template": url_template,
                "base_url": base_url,
                "path": path,
            }
            if body.auth_ref:
                tool_spec["auth_ref"] = body.auth_ref

            input_schema = _build_input_schema_from_operation(operation_with_merged)

            try:
                async with pool.acquire() as conn:
                    row = await conn.fetchrow(
                        """INSERT INTO workspace_tools
                               (project_id, name, description, kind, spec, input_schema,
                                requires_confirmation, is_destructive, enabled)
                           VALUES ($1, $2, $3, 'openapi', $4::jsonb, $5::jsonb, FALSE, FALSE, TRUE)
                           ON CONFLICT (project_id, name) DO UPDATE
                               SET description = EXCLUDED.description,
                                   spec        = EXCLUDED.spec,
                                   input_schema= EXCLUDED.input_schema
                           RETURNING id, project_id, name, description, kind, spec, input_schema,
                                     requires_confirmation, is_destructive, enabled, created_at,
                                     timeout_ms""",
                        project_id,
                        op_id,
                        description or None,
                        json.dumps(tool_spec),
                        json.dumps(input_schema),
                    )
                created.append(_row_to_out(row))
            except Exception as exc:
                logger.warning(
                    "import_openapi: failed to insert tool %r for project %s: %s",
                    op_id, project_id, exc,
                )

    if not created:
        raise HTTPException(422, detail="No operations found in the OpenAPI spec")

    return created


# ── Curl import ───────────────────────────────────────────────────────────────

@router.post("/parse-curl", response_model=ParseCurlOut)
async def parse_curl_command(
    project_id: UUID,
    body: ParseCurlIn,
    current_user: TokenData = Depends(get_current_user),
) -> ParseCurlOut:
    """Parse a raw curl command and return a tool spec (does not save to DB)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    try:
        from server.tools.parse_curl import parse_curl
        result = parse_curl(body.curl_text)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc))
    return ParseCurlOut(**result)


# ── Test endpoint ──────────────────────────────────────────────────────────────

@router.post("/{tool_id}/test")
async def test_tool(
    request: Request,
    project_id: UUID,
    tool_id: UUID,
    body: TestIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """
    Dry-run execute a tool with supplied arguments.
    Does NOT write to tool_executions.
    Rate-limited to 10 calls per project per minute.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    # Rate limit: 10/min per project
    allowed, retry_after = await _test_limiter.is_allowed(str(project_id), 10)
    if not allowed:
        raise HTTPException(
            429,
            detail="Tool test rate limit exceeded (10/min per project)",
            headers={"Retry-After": str(retry_after)},
        )

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, project_id, name, description, kind, spec, input_schema,
                      requires_confirmation, is_destructive, enabled, timeout_ms
               FROM workspace_tools
               WHERE project_id = $1 AND id = $2""",
            project_id, tool_id,
        )
    if not row:
        raise HTTPException(404, detail="Tool not found")

    from server.tools.executor import execute_tool
    result = await execute_tool(
        tool_row=dict(row),
        arguments=body.arguments,
        project_id=project_id,
        pool=pool,
        dry_run=True,
    )
    return result.to_dict()
