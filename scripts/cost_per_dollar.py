"""
Estimate responses-per-$1 under the new RAG settings.

Two passes:
  (A) Historical: pull the last N rows from `queries`, compute mean cost
      across the real traffic mix (cache hits + canned + Tier 1/2/3).
  (B) Theoretical: rebuild the cost from the config values and the new
      _RERANK_TOP_N=6 / similarity_threshold=0.20 retrieval, so we can
      project the *post-fix* number rather than the historical one.

Read-only against the DB. Doesn't call any LLM.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # type: ignore
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

import asyncpg  # type: ignore


# OpenAI pricing per token (mirrors server/channels/pipeline.py:_RAG_COST_MAP)
PRICE = {
    "gpt-4o-mini": {"in": 0.15 / 1_000_000, "out": 0.60 / 1_000_000, "cached": 0.075 / 1_000_000},
    "gpt-4o":      {"in": 2.50 / 1_000_000, "out": 10.00 / 1_000_000, "cached": 1.25 / 1_000_000},
}
EMBED_PER_TOK = 0.02 / 1_000_000


def _theoretical_cost(model: str = "gpt-4o-mini", *, rerank_top_n: int = 6) -> dict:
    """Per-tier expected cost using the *new* settings.

    Assumptions:
      - Chunk ~ 200 tokens (CHUNK_SIZE_TOKENS in server/chunking.py).
      - System prompt ~ 1200 tokens (stable, cache-eligible after first call).
      - History ~ 500 tokens average (Tier 3); 0 for Tier 2 (history dropped).
      - Output token caps from RAG_TIER_PROFILES.lower.max_tokens.medium.
      - 50% of stable system-prompt tokens land in OpenAI's cached bucket on
        the second+ call to the same project (auto-caching kicks in at 1024).
    """
    p = PRICE[model]

    def cost(prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> float:
        uncached = max(0, prompt_tokens - cached_tokens)
        return (
            p["in"] * uncached
            + p["cached"] * cached_tokens
            + p["out"] * completion_tokens
            + EMBED_PER_TOK * 30  # query embed ~30 tokens
        )

    tiers = {
        "cache_hit":     {"prompt": 0,    "cached": 0,    "completion": 0},
        "canned":        {"prompt": 0,    "cached": 0,    "completion": 0},
        # Tier 1: returns chunk verbatim, zero LLM tokens. Embed only.
        "tier1_verbatim":{"prompt": 0,    "cached": 0,    "completion": 0},
        # Tier 2: lean prompt (~150 tok), 6 chunks (~1200 tok), question (~30),
        #         no history. Output capped at 300.
        "tier2_mini":    {"prompt": 1400, "cached": 0,    "completion": 300},
        # Tier 3: stable prompt (~1200), 6 chunks (~1200), history (~500),
        #         question (~30). 1200 cached after first call. Output 400.
        "tier3_full":    {"prompt": 2930, "cached": 1200, "completion": 400},
    }

    out: dict[str, dict] = {}
    for name, t in tiers.items():
        c = cost(t["prompt"], t["cached"], t["completion"]) if name not in {"cache_hit", "canned"} else 0.0
        if name == "tier1_verbatim":
            c = EMBED_PER_TOK * 30
        out[name] = {**t, "cost_per_response": c, "responses_per_dollar": (1.0 / c) if c > 0 else float("inf")}
    return out


async def _historical(pool, days: int = 30) -> dict:
    async with pool.acquire() as conn:
        # Aggregate over recent traffic to get the actual mix
        rows = await conn.fetch(
            """SELECT tier,
                      count(*)::int AS n,
                      avg(cost_usd) AS avg_cost,
                      sum(cost_usd) AS sum_cost
                 FROM queries
                WHERE created_at >= now() - ($1::int || ' days')::interval
             GROUP BY tier
             ORDER BY n DESC"""
            , days,
        )
        totals = await conn.fetchrow(
            """SELECT count(*)::int AS n,
                      avg(cost_usd) AS avg_cost,
                      sum(cost_usd) AS sum_cost
                 FROM queries
                WHERE created_at >= now() - ($1::int || ' days')::interval"""
            , days,
        )
    return {
        "by_tier": [dict(r) for r in rows],
        "totals": dict(totals) if totals else {"n": 0, "avg_cost": None, "sum_cost": None},
    }


async def main() -> None:
    dburl = os.environ.get("DATABASE_URL")
    if not dburl:
        print("DATABASE_URL not set; skipping historical pass")
        hist = {"by_tier": [], "totals": {"n": 0, "avg_cost": None, "sum_cost": None}}
    else:
        # Honour the channel_binding=disable shim used by server.database
        dburl_safe = dburl.replace("channel_binding=require", "channel_binding=disable")
        pool = await asyncpg.create_pool(dburl_safe, ssl="require", min_size=1, max_size=2)
        try:
            hist = await _historical(pool, days=30)
        finally:
            await pool.close()

    th = _theoretical_cost("gpt-4o-mini", rerank_top_n=6)

    print("\n=== THEORETICAL (new settings: _RERANK_TOP_N=6, threshold=0.20, gpt-4o-mini) ===")
    print(f"{'tier':<16} {'in_tok':>7} {'cached':>7} {'out_tok':>7} {'$/resp':>12} {'resp/$1':>12}")
    for name, v in th.items():
        rpd = v["responses_per_dollar"]
        rpd_s = "inf" if rpd == float("inf") else f"{rpd:>12,.0f}"
        print(f"{name:<16} {v['prompt']:>7} {v['cached']:>7} {v['completion']:>7} "
              f"{v['cost_per_response']:>12.6f} {rpd_s}")

    # Realistic blended mix (calibrate from history once we have it)
    if hist["totals"]["n"]:
        total = hist["totals"]["n"]
        mix = {r["tier"]: r["n"] / total for r in hist["by_tier"]}
        print("\n=== HISTORICAL TRAFFIC MIX (last 30d) ===")
        for r in hist["by_tier"]:
            avg = float(r["avg_cost"] or 0)
            print(f"  {str(r['tier']):<16} n={r['n']:<5} share={r['n']/total*100:5.1f}%  "
                  f"avg_cost=${avg:.6f}")
        avg_hist = float(hist["totals"]["avg_cost"] or 0)
        sum_hist = float(hist["totals"]["sum_cost"] or 0)
        print(f"\nHistorical overall avg cost/response: ${avg_hist:.6f}")
        print(f"Historical responses per $1:         {(1/avg_hist if avg_hist>0 else float('inf')):,.0f}")
        print(f"Historical total spend (30d):        ${sum_hist:.4f}  over {total} responses")
    else:
        # Fall back to an industry-rough mix when there's no DB data
        mix = {
            "cache_hit":  0.10,
            "canned":     0.15,
            "tier1":      0.15,
            "tier2":      0.30,
            "rag_lower":  0.30,  # mapped to tier3_full
        }
        print("\n=== NO HISTORICAL DATA — using a rough default mix ===")

    # Project a blended cost using theoretical per-tier costs against the mix
    name_to_key = {
        "cache_hit": "cache_hit",
        "canned_specific": "canned",
        "canned_quick_q": "canned",
        "canned_unknown": "canned",
        "tier1": "tier1_verbatim",
        "tier2": "tier2_mini",
        "rag_lower": "tier3_full",
        "rag_higher": "tier3_full",
        "smalltalk": "tier1_verbatim",  # tiny; treat as ~free
        "strict_fallback": "tier1_verbatim",
        "self_healing": "tier3_full",
        "agentic": "tier3_full",
    }
    blended = 0.0
    for tier_name, share in mix.items():
        key = name_to_key.get(str(tier_name), "tier3_full")
        blended += share * th[key]["cost_per_response"]
    print(f"\n=== PROJECTED COST UNDER NEW SETTINGS (blended over historical mix) ===")
    print(f"Avg cost/response (projected): ${blended:.6f}")
    if blended > 0:
        print(f"Responses per $1:              {1/blended:,.0f}")
    else:
        print("Responses per $1:              inf")


if __name__ == "__main__":
    asyncio.run(main())
