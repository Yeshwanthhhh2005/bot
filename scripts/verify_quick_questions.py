"""
End-to-end verification of Quick Questions behavior.

Cases under test (matches the contract from the brief):

  Case 1 — Quick Question WITH a predefined answer
    Setup : starter_questions = [{question: Q1, answer: A1}, …]
    Action: POST /api/widget/query  question=Q1  project_id=…
    Expect: response.answer == A1 exactly (no LLM rewriting)
            queries row has tier in {'canned_quick','canned_specific'}
            queries.cost_usd == 0 and prompt_tokens IS NULL

  Case 2 — Quick Question WITHOUT a predefined answer
    Setup : starter_questions = [{question: Q2, answer: null}, …]
    Action: POST /api/widget/query  question=Q2  project_id=…
    Expect: response.answer is a normal LLM-generated string (varies)
            queries row has tier in {'rag_lower','rag_higher','smalltalk',
              'strict_fallback','self_healing'} (whichever applies)
            queries.cost_usd > 0 OR prompt_tokens > 0  (LLM was called)

We use direct DB writes to set the starter_questions instead of going
through the authenticated PUT endpoint. The pipeline reads the same
column either way, and the cache is invalidated explicitly. The original
starter_questions for the project are saved + restored at end so this
script is non-destructive to your real config.

Usage:
    python scripts/verify_quick_questions.py
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from uuid import uuid4

import asyncpg
import httpx
from dotenv import load_dotenv

# ── Config ─────────────────────────────────────────────────────────────────
PROJECT_ID = "2de3e978-abb5-473a-9809-5310f267fa25"  # BodhaSoft project
BASE_URL = "http://127.0.0.1:5000"

# Use unique question text so we don't clash with existing
# specific_questions / quick_questions that might match by fuzzy logic.
SUFFIX = f"_{int(time.time())}"
Q1 = f"What is the verification test number one {SUFFIX}?"
A1 = f"Predefined exact answer one {SUFFIX}. No LLM involved."
Q2 = f"What is the verification test number two {SUFFIX}?"
# Q2 has no answer — expect RAG/LLM to handle it.


def _norm_db_url() -> str:
    """Strip channel_binding for asyncpg compatibility (matches server.database)."""
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    url = os.environ["DATABASE_URL"]
    return re.sub(r"[?&]channel_binding=\w+", "", url)


async def _set_starter_questions(conn, project_id: str, entries: list[dict]) -> dict:
    """Set chatbot_config.starter_questions on *project_id*; return prior config."""
    row = await conn.fetchrow(
        "SELECT chatbot_config FROM projects WHERE id = $1", project_id
    )
    if not row:
        raise SystemExit(f"project {project_id} not found")
    raw = row["chatbot_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    prior_starters = cfg.get("starter_questions", [])
    cfg["starter_questions"] = entries
    await conn.execute(
        "UPDATE projects SET chatbot_config = $1::jsonb WHERE id = $2",
        json.dumps(cfg), project_id,
    )
    return prior_starters


async def _invalidate_caches(base: str, project_id: str) -> None:
    """No public cache-bust endpoint exists, so we hit the widget-config
    public endpoint (which itself busts on PUT) — but the simpler way is to
    rely on the in-process LRU TTL. For this script, the widget_config cache
    isn't on the answer path; query_cache could be. We avoid query_cache
    pollution by using unique question text per run (SUFFIX above)."""
    # Touch /api/widget/config to ensure widget_config_cache is at least
    # consistent with the row we just wrote.
    async with httpx.AsyncClient(timeout=5.0) as c:
        await c.get(f"{base}/api/widget/config", params={"project_id": project_id})


async def _post_query(
    client: httpx.AsyncClient, question: str
) -> tuple[int, dict, float]:
    t0 = time.monotonic()
    r = await client.post(
        f"{BASE_URL}/api/widget/query",
        json={"question": question, "project_id": PROJECT_ID},
        timeout=30.0,
    )
    ms = (time.monotonic() - t0) * 1000
    try:
        body = r.json()
    except Exception:
        body = {"_raw": r.text[:400]}
    return r.status_code, body, ms


async def _latest_query_row(conn, question: str) -> dict | None:
    row = await conn.fetchrow(
        """SELECT tier, model, prompt_tokens, completion_tokens, cached_tokens,
                  cost_usd, response_time_ms, created_at
             FROM queries
            WHERE project_id = $1 AND question = $2
            ORDER BY created_at DESC LIMIT 1""",
        PROJECT_ID, question,
    )
    return dict(row) if row else None


def _pretty(d: dict) -> str:
    return json.dumps(d, default=str, indent=2)


async def main() -> int:
    url = _norm_db_url()
    conn = await asyncpg.connect(url)

    # Snapshot original starters so we can restore them at the end.
    snapshot_row = await conn.fetchrow(
        "SELECT chatbot_config FROM projects WHERE id = $1", PROJECT_ID
    )
    snapshot_raw = snapshot_row["chatbot_config"] if snapshot_row else "{}"
    snapshot_cfg = (
        json.loads(snapshot_raw) if isinstance(snapshot_raw, str)
        else dict(snapshot_raw or {})
    )
    original_starters = snapshot_cfg.get("starter_questions", [])
    print(f"Saved original starter_questions (count={len(original_starters)})")

    failures: list[str] = []
    try:
        # ── Inject test starters ───────────────────────────────────────────
        await _set_starter_questions(conn, PROJECT_ID, [
            {"question": Q1, "answer": A1},
            {"question": Q2, "answer": None},
        ])
        await _invalidate_caches(BASE_URL, PROJECT_ID)
        print(f"Injected test starters:")
        print(f"  Q1 (with answer):   {Q1!r}")
        print(f"  A1 (expected):      {A1!r}")
        print(f"  Q2 (without ans):   {Q2!r}")
        print()

        async with httpx.AsyncClient() as client:
            # ── Pre-flight ──────────────────────────────────────────────────
            r = await client.get(f"{BASE_URL}/health", timeout=5.0)
            if r.status_code != 200:
                print(f"FAIL pre-flight: GET /health -> {r.status_code}")
                return 2

            # ── CASE 1 ──────────────────────────────────────────────────────
            print("=" * 60)
            print("CASE 1 -- Quick Question WITH a predefined answer")
            print("=" * 60)
            status, body, ms = await _post_query(client, Q1)
            print(f"  HTTP {status} in {ms:.0f} ms")
            print(f"  response.answer = {body.get('answer')!r}")
            if status != 200:
                failures.append(f"Case 1: HTTP {status}, body={body}")
            elif body.get("answer") != A1:
                failures.append(
                    f"Case 1: answer mismatch.\n"
                    f"    expected: {A1!r}\n"
                    f"    actual:   {body.get('answer')!r}"
                )
            else:
                print("  [OK]answer matches predefined string exactly")

            # Allow the fire-and-forget analytics task to land
            await asyncio.sleep(1.0)
            row = await _latest_query_row(conn, Q1)
            print(f"  queries row: {_pretty(row) if row else 'NONE'}")
            if not row:
                failures.append("Case 1: no row written to queries table")
            else:
                tier = row.get("tier") or ""
                if not tier.startswith("canned_"):
                    failures.append(
                        f"Case 1: expected tier startswith 'canned_', got {tier!r}"
                    )
                if row.get("prompt_tokens") not in (None, 0):
                    failures.append(
                        f"Case 1: prompt_tokens should be NULL/0 (no LLM), "
                        f"got {row['prompt_tokens']}"
                    )
                cost = row.get("cost_usd")
                if cost is not None and float(cost) != 0:
                    failures.append(
                        f"Case 1: cost_usd should be 0 for canned, got {cost}"
                    )
                if (not failures or
                    not any(f.startswith("Case 1") for f in failures)):
                    print("  [OK]tier classification, tokens, and cost all consistent with canned hit")

            # ── CASE 2 ──────────────────────────────────────────────────────
            print()
            print("=" * 60)
            print("CASE 2 -- Quick Question WITHOUT a predefined answer")
            print("=" * 60)
            status, body, ms = await _post_query(client, Q2)
            print(f"  HTTP {status} in {ms:.0f} ms")
            ans = body.get("answer") or ""
            print(f"  response.answer (truncated): {ans[:140]!r}{'...' if len(ans)>140 else ''}")
            if status != 200:
                failures.append(f"Case 2: HTTP {status}, body={body}")
            elif not ans.strip():
                failures.append("Case 2: empty answer string")
            elif ans == A1:
                failures.append("Case 2: answer EQUALS A1 — leakage from Case 1 cache")

            await asyncio.sleep(1.5)
            row = await _latest_query_row(conn, Q2)
            print(f"  queries row: {_pretty(row) if row else 'NONE'}")
            if not row:
                failures.append("Case 2: no row written to queries table")
            else:
                tier = row.get("tier") or ""
                if tier.startswith("canned_") or tier == "cache_hit":
                    failures.append(
                        f"Case 2: expected RAG/LLM tier, got {tier!r} — "
                        f"would mean canned matched something it shouldn't have"
                    )
                tok = row.get("prompt_tokens") or 0
                if tok == 0:
                    failures.append(
                        f"Case 2: prompt_tokens=0 (no LLM call) — "
                        f"RAG path should have called the model"
                    )
                if (not failures or
                    not any(f.startswith("Case 2") for f in failures)):
                    print("  [OK]tier indicates RAG/LLM path was taken and tokens > 0")

    finally:
        # ── Restore original starters ─────────────────────────────────────
        cur = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", PROJECT_ID
        )
        cfg = json.loads(cur["chatbot_config"]) if isinstance(cur["chatbot_config"], str) else dict(cur["chatbot_config"] or {})
        cfg["starter_questions"] = original_starters
        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb WHERE id = $2",
            json.dumps(cfg), PROJECT_ID,
        )
        await conn.close()
        print()
        print(f"Restored original starter_questions (count={len(original_starters)})")

    print()
    if failures:
        print("=" * 60)
        print(f"FAILED ({len(failures)} issue(s))")
        print("=" * 60)
        for f in failures:
            print(f"  *{f}")
        return 1

    print("=" * 60)
    print("PASS — both Quick Questions cases behave as specified")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
