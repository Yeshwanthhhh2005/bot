"""
Agent eval routes — CRUD for eval cases and synchronous run-all.

GET    /api/projects/{project_id}/evals/cases              list cases
POST   /api/projects/{project_id}/evals/cases              create case
PATCH  /api/projects/{project_id}/evals/cases/{case_id}    update case
DELETE /api/projects/{project_id}/evals/cases/{case_id}    delete case
POST   /api/projects/{project_id}/evals/run                run all cases
GET    /api/projects/{project_id}/evals/runs/latest        last run summary

Scoring rules:
  - expected_tool_calls ⊆ actual_tool_calls  (set subset, order-independent)
  - all expected_keywords present in actual_response (case-insensitive)
  - passed = both conditions satisfied  (vacuously true when both lists are empty)
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.middleware.rate_limit import SlidingWindowLimiter
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/evals",
    tags=["Agent Evals"],
)

# 5 runs per project per 10 minutes — prevents hammering OpenAI
_run_limiter = SlidingWindowLimiter(window_secs=600, key_prefix="rl:eval-run")


# ── Auth helper ────────────────────────────────────────────────────────────────

async def _require_manage(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


# ── Pydantic models ────────────────────────────────────────────────────────────

class EvalCaseIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    user_message: str = Field(..., min_length=1, max_length=5000)
    expected_tool_calls: list[str] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)


class EvalCaseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    user_message: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    expected_tool_calls: Optional[list[str]] = None
    expected_keywords: Optional[list[str]] = None


class EvalCaseOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    user_message: str
    expected_tool_calls: list[str]
    expected_keywords: list[str]
    created_at: str


class LatestRunCaseResult(BaseModel):
    case_id: UUID
    passed: bool


class LatestRunOut(BaseModel):
    run_id: UUID
    created_at: str
    system_prompt_hash: str
    passed: int
    total: int
    results: list[LatestRunCaseResult]


class EvalCaseResult(BaseModel):
    case_id: UUID
    name: str
    passed: bool
    actual_response: str
    actual_tool_calls: list[str]
    tokens: int
    cost_usd: float


class EvalRunSummary(BaseModel):
    run_id: UUID
    passed: int
    total: int


class EvalRunOut(BaseModel):
    run_id: UUID
    system_prompt_hash: str
    passed: int
    total: int
    results: list[EvalCaseResult]
    newly_passed: int = 0
    regressions: int = 0
    prev: Optional[EvalRunSummary] = None


# ── Row helper ─────────────────────────────────────────────────────────────────

def _row_to_case(r) -> EvalCaseOut:
    etc = r["expected_tool_calls"]
    ek = r["expected_keywords"]
    return EvalCaseOut(
        id=r["id"],
        project_id=r["project_id"],
        name=r["name"],
        user_message=r["user_message"],
        expected_tool_calls=list(etc) if etc else [],
        expected_keywords=list(ek) if ek else [],
        created_at=r["created_at"].isoformat(),
    )


# ── CRUD routes ────────────────────────────────────────────────────────────────

@router.get("/cases", response_model=list[EvalCaseOut])
async def list_cases(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[EvalCaseOut]:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, project_id, name, user_message, expected_tool_calls,
                      expected_keywords, created_at
               FROM agent_eval_cases
               WHERE project_id = $1
               ORDER BY created_at ASC""",
            project_id,
        )
    return [_row_to_case(r) for r in rows]


@router.post("/cases", response_model=EvalCaseOut, status_code=201)
async def create_case(
    project_id: UUID,
    body: EvalCaseIn,
    current_user: TokenData = Depends(get_current_user),
) -> EvalCaseOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO agent_eval_cases
                   (project_id, name, user_message, expected_tool_calls, expected_keywords)
               VALUES ($1, $2, $3, $4, $5)
               RETURNING id, project_id, name, user_message,
                         expected_tool_calls, expected_keywords, created_at""",
            project_id,
            body.name,
            body.user_message,
            body.expected_tool_calls,
            body.expected_keywords,
        )
    return _row_to_case(row)


@router.patch("/cases/{case_id}", response_model=EvalCaseOut)
async def update_case(
    project_id: UUID,
    case_id: UUID,
    body: EvalCaseUpdate,
    current_user: TokenData = Depends(get_current_user),
) -> EvalCaseOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    updates: list[str] = []
    values: list = []
    idx = 1

    def _add(col: str, val) -> None:
        nonlocal idx
        updates.append(f"{col} = ${idx}")
        values.append(val)
        idx += 1

    if body.name is not None:
        _add("name", body.name)
    if body.user_message is not None:
        _add("user_message", body.user_message)
    if body.expected_tool_calls is not None:
        _add("expected_tool_calls", body.expected_tool_calls)
    if body.expected_keywords is not None:
        _add("expected_keywords", body.expected_keywords)

    if not updates:
        raise HTTPException(400, detail="No fields to update")

    values.extend([project_id, case_id])
    sql = (
        f"UPDATE agent_eval_cases SET {', '.join(updates)} "
        f"WHERE project_id = ${idx} AND id = ${idx + 1} "
        "RETURNING id, project_id, name, user_message, "
        "expected_tool_calls, expected_keywords, created_at"
    )
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *values)
    if not row:
        raise HTTPException(404, detail="Eval case not found")
    return _row_to_case(row)


@router.delete("/cases/{case_id}", status_code=204, response_class=Response)
async def delete_case(
    project_id: UUID,
    case_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM agent_eval_cases WHERE project_id = $1 AND id = $2",
            project_id, case_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Eval case not found")
    return Response(status_code=204)


# ── Run endpoint ───────────────────────────────────────────────────────────────

@router.post("/run", response_model=EvalRunOut)
async def run_evals(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> EvalRunOut:
    """
    Execute all eval cases against the current system prompt.

    Each case runs through the full agentic loop with test_mode=True
    (no quota, no session, tool calls dry-run).  Real OpenAI API calls
    are made, so this endpoint can take 5–30 s for large suites.

    Rate limited to 5 runs per project per 10 minutes.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    allowed, retry_after = await _run_limiter.is_allowed(str(project_id), 5)
    if not allowed:
        raise HTTPException(
            429,
            detail="Eval run rate limit exceeded (5 per 10 min per project)",
            headers={"Retry-After": str(retry_after)},
        )

    # ── Load cases ────────────────────────────────────────────────────────────
    async with pool.acquire() as conn:
        case_rows = await conn.fetch(
            """SELECT id, name, user_message, expected_tool_calls, expected_keywords
               FROM agent_eval_cases
               WHERE project_id = $1
               ORDER BY created_at ASC""",
            project_id,
        )
    if not case_rows:
        raise HTTPException(400, detail="No eval cases defined for this project")

    # ── Load project config ───────────────────────────────────────────────────
    async with pool.acquire() as conn:
        proj = await conn.fetchrow(
            "SELECT widget_config, chatbot_config, agentic_model, strict_rules "
            "FROM projects WHERE id = $1",
            project_id,
        )
    if not proj:
        raise HTTPException(404, detail="Project not found")

    from server.config import get_settings
    from server.routes.widget_public import _build_system_prompt

    settings = get_settings()
    raw_w = proj["widget_config"]
    w_cfg = json.loads(raw_w) if isinstance(raw_w, str) else (raw_w or {})
    bot_name = w_cfg.get("bot_name", "Assistant")

    raw_cc = proj["chatbot_config"]
    cc = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})

    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cc)
    agentic_model: str = proj.get("agentic_model") or "gpt-4o"
    strict_rules: bool = bool(proj.get("strict_rules", True))
    prompt_hash = hashlib.sha256(system_prompt.encode()).hexdigest()[:16]

    # ── Find previous run for diff ────────────────────────────────────────────
    async with pool.acquire() as conn:
        prev_row = await conn.fetchrow(
            """SELECT run_id,
                      COUNT(*) FILTER (WHERE passed)::int AS passed,
                      COUNT(*)::int AS total
               FROM agent_eval_runs
               WHERE project_id = $1
               GROUP BY run_id
               ORDER BY MAX(created_at) DESC
               LIMIT 1""",
            project_id,
        )
    prev_run_id: UUID | None = prev_row["run_id"] if prev_row else None
    prev_passed = int(prev_row["passed"] or 0) if prev_row else 0
    prev_total = int(prev_row["total"] or 0) if prev_row else 0

    # ── Execute each case ─────────────────────────────────────────────────────
    from server.channels.agentic_loop import run_agentic_turn

    run_id = uuid4()
    results: list[EvalCaseResult] = []

    for case_row in case_rows:
        case_id: UUID = case_row["id"]
        collected_tools: list[str] = []

        async def _emit(event: str, data: dict, _t: list = collected_tools) -> None:
            if event == "tool_call":
                _t.append(data.get("name", ""))

        try:
            final = await run_agentic_turn(
                project_id=project_id,
                conversation_id=None,
                user_message=case_row["user_message"],
                history=[],
                emit=_emit,
                pool=pool,
                system_prompt=system_prompt,
                test_mode=True,
                strict_rules=strict_rules,
                model=agentic_model,
            )
            actual_response = final.text or ""
            tokens = final.prompt_tokens + final.completion_tokens
            cost = final.estimated_cost_usd
        except Exception as exc:
            logger.warning("eval run: case %s failed with exception: %s", case_id, exc)
            actual_response = ""
            tokens = 0
            cost = 0.0

        # ── Score ──────────────────────────────────────────────────────────────
        expected_tools = set(case_row["expected_tool_calls"] or [])
        tools_ok = expected_tools <= set(collected_tools)

        lower_resp = actual_response.lower()
        keywords_ok = all(
            kw.lower() in lower_resp for kw in (case_row["expected_keywords"] or [])
        )
        passed = tools_ok and keywords_ok

        results.append(EvalCaseResult(
            case_id=case_id,
            name=case_row["name"],
            passed=passed,
            actual_response=actual_response,
            actual_tool_calls=collected_tools,
            tokens=tokens,
            cost_usd=cost,
        ))

    # ── Persist results ───────────────────────────────────────────────────────
    async with pool.acquire() as conn:
        for r in results:
            await conn.execute(
                """INSERT INTO agent_eval_runs
                       (run_id, project_id, system_prompt_hash, case_id, passed,
                        actual_response, actual_tool_calls, tokens, cost_usd)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                run_id,
                project_id,
                prompt_hash,
                r.case_id,
                r.passed,
                r.actual_response,
                list(r.actual_tool_calls),
                r.tokens,
                float(r.cost_usd),
            )

    # ── Compute diff vs previous run ──────────────────────────────────────────
    newly_passed = 0
    regressions = 0
    if prev_run_id is not None:
        try:
            async with pool.acquire() as conn:
                diff = await conn.fetchrow(
                    """
                    WITH prev AS (
                        SELECT case_id, passed FROM agent_eval_runs WHERE run_id = $1
                    ),
                    curr AS (
                        SELECT case_id, passed FROM agent_eval_runs WHERE run_id = $2
                    )
                    SELECT
                        COUNT(*) FILTER (
                            WHERE cr.passed AND (pr.passed IS NULL OR NOT pr.passed)
                        )::int AS newly_passed,
                        COUNT(*) FILTER (
                            WHERE NOT cr.passed AND pr.passed = TRUE
                        )::int AS regressions
                    FROM curr cr
                    LEFT JOIN prev pr ON pr.case_id = cr.case_id
                    """,
                    prev_run_id,
                    run_id,
                )
            if diff:
                newly_passed = int(diff["newly_passed"] or 0)
                regressions = int(diff["regressions"] or 0)
        except Exception as exc:
            logger.warning("eval run: diff query failed: %s", exc)

    total_passed = sum(1 for r in results if r.passed)

    return EvalRunOut(
        run_id=run_id,
        system_prompt_hash=prompt_hash,
        passed=total_passed,
        total=len(results),
        results=results,
        newly_passed=newly_passed,
        regressions=regressions,
        prev=EvalRunSummary(run_id=prev_run_id, passed=prev_passed, total=prev_total)
        if prev_run_id is not None
        else None,
    )


# ── Latest run summary ─────────────────────────────────────────────────────────

@router.get("/runs/latest", response_model=Optional[LatestRunOut])
async def get_latest_run(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Optional[LatestRunOut]:
    """Return the most recent eval run summary, or null if no runs exist."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        # Find the most recent run_id
        run_row = await conn.fetchrow(
            """SELECT run_id, MAX(created_at) AS run_at, system_prompt_hash
               FROM agent_eval_runs
               WHERE project_id = $1
               GROUP BY run_id, system_prompt_hash
               ORDER BY MAX(created_at) DESC
               LIMIT 1""",
            project_id,
        )
        if not run_row:
            return None

        run_id = run_row["run_id"]
        case_rows = await conn.fetch(
            "SELECT case_id, passed FROM agent_eval_runs WHERE run_id = $1",
            run_id,
        )

    results = [LatestRunCaseResult(case_id=r["case_id"], passed=r["passed"]) for r in case_rows]
    total = len(results)
    passed = sum(1 for r in results if r.passed)

    return LatestRunOut(
        run_id=run_row["run_id"],
        created_at=run_row["run_at"].isoformat(),
        system_prompt_hash=run_row["system_prompt_hash"],
        passed=passed,
        total=total,
        results=results,
    )
