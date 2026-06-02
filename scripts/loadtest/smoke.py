"""
Smoke load test for BotPlexus widget query endpoint.

Replaces the k6 script in docs/LOAD-AND-COST-ANALYSIS.md Appendix A with a
pure-Python equivalent so no extra install is needed. Uses asyncio + httpx
to drive N concurrent "virtual users" against /api/widget/query.

Each virtual user runs a loop:
  1. pick a question from a hand-tuned mix (canned hits, RAG hits, smalltalk)
  2. POST to /api/widget/query
  3. record latency + status
  4. sleep 1–3 sec to mimic a human reading a reply
  5. repeat until the test duration is up

At the end, prints p50/p90/p95/p99 latency, error rate, RPS, and a tier
breakdown pulled from the queries table.

Usage:
    python scripts/loadtest/smoke.py \
        --base http://127.0.0.1:5000 \
        --project-id <uuid> \
        --vus 5 --duration 120
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass, field

import httpx


# Hand-tuned mix targeting the BodhaSoft test project (94 chunks indexed).
# Approximate ratios match the §2.4 distribution from the analysis report:
#   ~10% smalltalk, ~30% canned-likely, ~55% RAG, ~5% out-of-scope.
QUERIES = [
    # Smalltalk → tier=smalltalk, no LLM round-trip past the minimal prompt
    ("hi", "smalltalk"),
    ("thanks", "smalltalk"),
    # Canned-likely (depends on project's specific/quick questions)
    ("pricing", "maybe_canned"),
    ("contact", "maybe_canned"),
    # Real RAG queries against the BodhaSoft KB
    ("What courses do you offer?", "rag"),
    ("Tell me about your live classes", "rag"),
    ("How does the assessment system work?", "rag"),
    ("Do you have Java courses?", "rag"),
    ("What technologies do you teach?", "rag"),
    ("How can I get certified?", "rag"),
    ("Walk me through the learning approach", "rag"),
    # Out-of-scope (forces a "I don't know" reply, still costs LLM)
    ("What is the weather in Mumbai today?", "oos"),
]


@dataclass
class Sample:
    """One HTTP call's outcome."""
    intent: str        # tag from QUERIES (smalltalk/rag/oos/…)
    status: int        # HTTP status code (0 on transport error)
    latency_ms: float  # end-to-end wall time
    error: str | None = None


@dataclass
class Aggregate:
    samples: list[Sample] = field(default_factory=list)
    start_ts: float = 0.0
    end_ts: float = 0.0


def percentile(values: list[float], pct: float) -> float:
    """Naive percentile (sorted-array index). Fine for ≤ a few thousand samples."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[k]


async def vu_loop(
    vu_id: int,
    base: str,
    project_id: str,
    deadline: float,
    agg: Aggregate,
    client: httpx.AsyncClient,
) -> None:
    """One virtual user. Bounces queries against /api/widget/query until *deadline*.

    Sessions are sticky per-VU (matches a real user reusing the same widget
    session across turns). We rotate the session every ~5 turns so the
    response cache + history-window heuristics get exercised.
    """
    session_id: str | None = None
    turn = 0
    rng = random.Random(vu_id)  # deterministic per-VU mix
    while time.monotonic() < deadline:
        if turn % 5 == 0:
            session_id = None  # next request will create a fresh session
        question, intent = rng.choice(QUERIES)
        payload = {"question": question, "project_id": project_id}
        if session_id:
            payload["session_id"] = session_id

        t0 = time.monotonic()
        status = 0
        err: str | None = None
        try:
            r = await client.post(
                f"{base}/api/widget/query",
                json=payload,
                timeout=30.0,
            )
            status = r.status_code
            if status == 200:
                try:
                    session_id = r.json().get("session_id") or session_id
                except Exception:
                    pass
            else:
                err = f"http_{status}: {r.text[:120]}"
        except httpx.TimeoutException:
            err = "timeout"
        except Exception as exc:
            err = type(exc).__name__
        latency_ms = (time.monotonic() - t0) * 1000

        agg.samples.append(Sample(intent=intent, status=status,
                                  latency_ms=latency_ms, error=err))
        turn += 1
        # Mimic human read time. Half-normal around 2s, capped 0.3–5s.
        await asyncio.sleep(max(0.3, min(5.0, rng.gauss(2.0, 1.2))))


async def run(base: str, project_id: str, vus: int, duration: int) -> Aggregate:
    """Drive *vus* concurrent virtual users for *duration* seconds."""
    agg = Aggregate()
    deadline = time.monotonic() + duration

    # Single client shared across all VUs so connection reuse mirrors a
    # real browser pool. limits prevent us from accidentally DDoSing
    # ourselves with a huge keepalive pool.
    limits = httpx.Limits(max_connections=max(vus * 2, 10),
                          max_keepalive_connections=max(vus, 5))
    async with httpx.AsyncClient(limits=limits) as client:
        agg.start_ts = time.monotonic()
        tasks = [asyncio.create_task(
            vu_loop(i, base, project_id, deadline, agg, client)
        ) for i in range(vus)]
        await asyncio.gather(*tasks, return_exceptions=True)
        agg.end_ts = time.monotonic()
    return agg


def print_report(agg: Aggregate, vus: int, duration: int) -> None:
    total = len(agg.samples)
    if total == 0:
        print("no samples captured")
        return
    wall = agg.end_ts - agg.start_ts
    rps = total / wall if wall > 0 else 0.0

    ok = [s for s in agg.samples if s.status == 200]
    err = [s for s in agg.samples if s.status != 200]
    err_rate = (len(err) / total) * 100

    latencies = [s.latency_ms for s in ok]
    p50 = percentile(latencies, 50)
    p90 = percentile(latencies, 90)
    p95 = percentile(latencies, 95)
    p99 = percentile(latencies, 99)
    pmax = max(latencies) if latencies else 0

    print()
    print("=" * 64)
    print("BotPlexus smoke load test — RESULTS")
    print("=" * 64)
    print(f"VUs            : {vus}")
    print(f"Duration       : {duration}s (wall {wall:.1f}s)")
    print(f"Total requests : {total}")
    print(f"Successful     : {len(ok)}")
    print(f"Failed         : {len(err)}  ({err_rate:.2f}%)")
    print(f"Throughput     : {rps:.2f} req/s")
    print()
    print("Latency (successful only, ms):")
    print(f"  p50 = {p50:>8.0f}")
    print(f"  p90 = {p90:>8.0f}")
    print(f"  p95 = {p95:>8.0f}")
    print(f"  p99 = {p99:>8.0f}")
    print(f"  max = {pmax:>8.0f}")
    print()
    intent_breakdown = Counter(s.intent for s in agg.samples)
    print("Intent mix actually run:")
    for intent, n in intent_breakdown.most_common():
        print(f"  {intent:15s} = {n}")
    if err:
        print()
        print("Error types:")
        for et, n in Counter(s.error or f"http_{s.status}" for s in err).most_common(10):
            print(f"  {et:30s} = {n}")
    print("=" * 64)


async def query_tier_breakdown(
    duration: int, base_clock_offset: float = 60.0
) -> None:
    """Pull the tier rollup from the queries table for the test window."""
    try:
        import asyncpg
        from dotenv import load_dotenv  # type: ignore
    except ImportError:
        print("(skip DB rollup — asyncpg or dotenv not installed)")
        return
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        print("(skip DB rollup — DATABASE_URL not set)")
        return
    url = re.sub(r"[?&]channel_binding=\w+", "", url)
    try:
        conn = await asyncpg.connect(url)
        rows = await conn.fetch(
            """SELECT tier, count(*) AS n,
                      avg(response_time_ms) AS avg_ms,
                      avg(cost_usd) AS avg_cost,
                      sum(cost_usd) AS total_cost,
                      avg(prompt_tokens) AS avg_prompt,
                      avg(completion_tokens) AS avg_completion
                 FROM queries
                WHERE created_at >= now() - (interval '1 second' * $1)
                GROUP BY tier ORDER BY n DESC""",
            duration + base_clock_offset,
        )
        await conn.close()
    except Exception as exc:
        print(f"(skip DB rollup — query failed: {exc})")
        return
    if not rows:
        print("(no rows in queries table for the test window)")
        return
    print()
    print("Per-tier cost rollup (from queries table):")
    print(f"  {'tier':18s} {'n':>5s} {'avg_ms':>8s} {'avg_in':>7s} {'avg_out':>8s} {'avg_$':>10s} {'total_$':>10s}")
    for r in rows:
        print(f"  {(r['tier'] or 'unknown'):18s} "
              f"{r['n']:>5d} "
              f"{(r['avg_ms'] or 0):>8.0f} "
              f"{(r['avg_prompt'] or 0):>7.0f} "
              f"{(r['avg_completion'] or 0):>8.0f} "
              f"{float(r['avg_cost'] or 0):>10.6f} "
              f"{float(r['total_cost'] or 0):>10.6f}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:5000")
    p.add_argument("--project-id", required=True)
    p.add_argument("--vus", type=int, default=5)
    p.add_argument("--duration", type=int, default=120,
                   help="seconds to drive load")
    p.add_argument("--no-db-rollup", action="store_true",
                   help="skip the cost rollup at the end")
    return p.parse_args(argv)


async def main(argv: list[str]) -> int:
    args = parse_args(argv)

    # Pre-flight: confirm server is up before burning OpenAI quota
    try:
        async with httpx.AsyncClient(timeout=5.0) as c:
            r = await c.get(f"{args.base}/health")
            if r.status_code != 200:
                print(f"pre-flight failed: GET /health → {r.status_code}")
                return 2
    except Exception as exc:
        print(f"pre-flight failed: {exc}")
        return 2

    print(f"Driving {args.vus} VUs for {args.duration}s against {args.base}")
    print(f"Project: {args.project_id}")
    print()

    agg = await run(args.base, args.project_id, args.vus, args.duration)
    print_report(agg, args.vus, args.duration)
    if not args.no_db_rollup:
        await query_tier_breakdown(args.duration)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
