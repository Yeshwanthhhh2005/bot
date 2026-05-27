"""
Same end-to-end Quick Questions contract as verify_quick_questions.py,
but exercises the SSE streaming endpoint at /api/widget/query/stream.

This matters because plans with allow_streaming=true (Pro / Business /
Scale / Enterprise) use the streaming endpoint in the live widget, while
free / starter plans use the non-streaming one. Both paths must honor
the canned-answer short-circuit identically — otherwise a Business
customer's "Quick Question with predefined answer" silently routes
through the LLM and bills them for it.

Method:
  - Inject the same two test starters as the non-streaming verifier.
  - Send each question to /api/widget/query/stream.
  - Reassemble the streamed text from token events.
  - For Case 1: assembled answer must equal A1 exactly.
  - For Case 2: assembled answer must be non-empty and != A1.

Restores the project's original starter_questions on exit (success or
failure) so this script is non-destructive.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

import asyncpg
import httpx
from dotenv import load_dotenv

PROJECT_ID = "2de3e978-abb5-473a-9809-5310f267fa25"
BASE_URL = "http://127.0.0.1:5000"

SUFFIX = f"_{int(time.time())}"
Q1 = f"Streaming verification question one {SUFFIX}?"
A1 = f"Streaming predefined exact answer one {SUFFIX}. No LLM involved."
Q2 = f"Streaming verification question two {SUFFIX}?"


def _norm_db_url() -> str:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    return re.sub(r"[?&]channel_binding=\w+", "", os.environ["DATABASE_URL"])


async def _collect_stream(question: str) -> tuple[str, list[str], int]:
    """POST a single question to the stream endpoint; return
    (assembled_text, raw_event_types, http_status)."""
    assembled = []
    event_types: list[str] = []
    async with httpx.AsyncClient(timeout=60.0) as c:
        async with c.stream(
            "POST",
            f"{BASE_URL}/api/widget/query/stream",
            json={"question": question, "project_id": PROJECT_ID},
            headers={"Accept": "text/event-stream"},
        ) as resp:
            status = resp.status_code
            if status != 200:
                body = await resp.aread()
                return body.decode(errors="replace")[:400], [], status
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data: "):
                    continue
                try:
                    evt = json.loads(line[6:])
                except Exception:
                    continue
                t = evt.get("type", "")
                event_types.append(t)
                if t == "token":
                    assembled.append(str(evt.get("content", "")))
    return "".join(assembled), event_types, status


async def main() -> int:
    url = _norm_db_url()
    conn = await asyncpg.connect(url)

    snapshot_row = await conn.fetchrow(
        "SELECT chatbot_config FROM projects WHERE id = $1", PROJECT_ID
    )
    snapshot_raw = snapshot_row["chatbot_config"]
    cfg = json.loads(snapshot_raw) if isinstance(snapshot_raw, str) else dict(snapshot_raw or {})
    original_starters = cfg.get("starter_questions", [])
    print(f"Saved original starter_questions (count={len(original_starters)})")

    failures: list[str] = []
    try:
        cfg["starter_questions"] = [
            {"question": Q1, "answer": A1},
            {"question": Q2, "answer": None},
        ]
        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb WHERE id = $2",
            json.dumps(cfg), PROJECT_ID,
        )
        # Bust the widget config + response cache. Touching /api/widget/config
        # repopulates widget_config_cache with the fresh chatbot_config.
        async with httpx.AsyncClient(timeout=5.0) as c:
            await c.get(f"{BASE_URL}/api/widget/config", params={"project_id": PROJECT_ID})

        # ── CASE 1 ─────────────────────────────────────────────────────────
        print()
        print("=" * 60)
        print("STREAMING CASE 1 -- Quick Question WITH predefined answer")
        print("=" * 60)
        ans, events, status = await _collect_stream(Q1)
        print(f"  HTTP {status}")
        print(f"  event types: {events[:6]}{'...' if len(events) > 6 else ''}")
        print(f"  assembled answer: {ans!r}")
        if status != 200:
            failures.append(f"Case 1 streaming: HTTP {status}")
        elif ans != A1:
            failures.append(
                f"Case 1 streaming: assembled answer != A1\n"
                f"    expected: {A1!r}\n"
                f"    actual:   {ans!r}"
            )
        else:
            print("  [OK] streaming canned answer matches predefined string exactly")

        await asyncio.sleep(1.0)
        row = await conn.fetchrow(
            """SELECT tier, prompt_tokens, cost_usd FROM queries
               WHERE project_id = $1 AND question = $2
               ORDER BY created_at DESC LIMIT 1""",
            PROJECT_ID, Q1,
        )
        print(f"  queries row: {dict(row) if row else 'NONE'}")
        # Streaming canned-answer path's analytics insert is the legacy 7-column
        # one (see widget_public.py:1676), so tier / cost will be NULL. The
        # KEY assertion is that prompt_tokens is NULL (no LLM was called).
        if row and (row["prompt_tokens"] or 0) != 0:
            failures.append(
                f"Case 1 streaming: prompt_tokens={row['prompt_tokens']} — LLM was called"
            )

        # ── CASE 2 ─────────────────────────────────────────────────────────
        print()
        print("=" * 60)
        print("STREAMING CASE 2 -- Quick Question WITHOUT predefined answer")
        print("=" * 60)
        ans, events, status = await _collect_stream(Q2)
        print(f"  HTTP {status}")
        print(f"  event types (first 6): {events[:6]}")
        print(f"  assembled answer (truncated): {ans[:140]!r}{'...' if len(ans)>140 else ''}")
        if status != 200:
            failures.append(f"Case 2 streaming: HTTP {status}")
        elif not ans.strip():
            failures.append("Case 2 streaming: empty assembled answer")
        elif ans == A1:
            failures.append("Case 2 streaming: answer == A1 (cache/canned leak)")
        else:
            print("  [OK] streaming returned a dynamic AI-generated response")

        await asyncio.sleep(1.5)
        row = await conn.fetchrow(
            """SELECT tier, prompt_tokens, cost_usd FROM queries
               WHERE project_id = $1 AND question = $2
               ORDER BY created_at DESC LIMIT 1""",
            PROJECT_ID, Q2,
        )
        print(f"  queries row: {dict(row) if row else 'NONE'}")
        # Streaming non-canned path also writes a legacy row; we can't assert
        # on tier here. The assembled answer test above is the meaningful one.

    finally:
        cur = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", PROJECT_ID
        )
        cur_cfg = json.loads(cur["chatbot_config"]) if isinstance(cur["chatbot_config"], str) else dict(cur["chatbot_config"] or {})
        cur_cfg["starter_questions"] = original_starters
        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb WHERE id = $2",
            json.dumps(cur_cfg), PROJECT_ID,
        )
        await conn.close()
        print()
        print(f"Restored original starter_questions (count={len(original_starters)})")

    print()
    if failures:
        print("=" * 60)
        print(f"STREAMING FAILED ({len(failures)} issue(s))")
        print("=" * 60)
        for f in failures:
            print(f"  * {f}")
        return 1

    print("=" * 60)
    print("STREAMING PASS -- both cases behave as specified")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
