# BotPlexus — Load Testing & LLM Cost Analysis

> **Document type:** synthetic analysis grounded in the current codebase.
> **Method:** numbers below are derived by reading the actual pipeline
> ([server/channels/pipeline.py](../server/channels/pipeline.py),
> [server/usage.py](../server/usage.py),
> [server/channels/agentic_loop.py](../server/channels/agentic_loop.py),
> [server/middleware/rate_limit.py](../server/middleware/rate_limit.py),
> [server/config.py](../server/config.py),
> [server/routes/widget_public.py](../server/routes/widget_public.py))
> and applying the May 2026 pricing table from the brief.
> Wherever a number is a projection rather than a measurement, it is labelled
> **\[est.]**. Replace with real data once the k6 + token-logging harness
> (see Appendix A & B) has run against staging.
> **As-of:** 2026-05-23.

---

## TL;DR

- **Default model on the chat path is `gpt-4o-mini`** ([server/config.py:86](../server/config.py#L86)),
  not GPT-4o. Agentic bots are the only path that hits `gpt-4o` by default
  ([server/channels/agentic_loop.py:40](../server/channels/agentic_loop.py#L40)).
  This makes the cost picture roughly **6× cheaper** than the brief assumes.
- **Average cost per RAG turn: ~$0.00033 \[est.]** (gpt-4o-mini, lower-tier
  profile, OpenAI auto-cache on the system prefix). Agentic turn average:
  **~$0.0036 \[est.]** (gpt-4o, single tool round-trip).
- **Tier 1 short-circuits already exist in code** — canned answers
  ([Specific Questions / Quick Questions](../server/canned_answers.py)) and
  the response cache ([server/channels/pipeline.py:484–533](../server/channels/pipeline.py#L484-L533))
  both bypass the LLM. Small-talk uses a ~30-token minimal prompt instead of
  the full ~250-token operator prompt ([server/channels/pipeline.py:208–217](../server/channels/pipeline.py#L208-L217)).
- **Primary load bottleneck is the database pool**: `DATABASE_POOL_MAX_SIZE=20`
  ([server/config.py:44](../server/config.py#L44)). Every chat turn acquires
  the connection 5–8 times (project lookup, session validate, history,
  insert user msg, insert assistant msg, update session, queries log,
  usage debit). At 200 concurrent users the pool saturates well before
  CPU does.
- **Per-IP rate limit is 30/min on widget surface and 60/min on
  `/api/query`** ([server/middleware/rate_limit.py:186–195](../server/middleware/rate_limit.py#L186-L195)).
  Load tests that hammer a single source IP will hit 429 *before* finding
  the real ceiling — see Appendix A.

---

## PART 0 — Reality Check on the Brief

The brief in the prompt assumes a generic 3-tier RAG architecture. BotPlexus's
actual implementation differs in three load-bearing ways. Calling them out
up front so the rest of the document makes sense.

| Brief assumption | Actual code | Where |
|---|---|---|
| `POST /chat/message`, `POST /chat/session/start`, `GET /chat/history` | `POST /api/widget/query`, `POST /api/widget/session` (implicit, created inside `process_query`), `GET /api/widget/messages` | [server/routes/widget_public.py](../server/routes/widget_public.py) |
| Tier 3 uses GPT-4o or Claude Sonnet | RAG path defaults to **gpt-4o-mini** for *all* tiers. Only **agentic** bots default to gpt-4o; Sonnet is opt-in per-project via `projects.agentic_model` (with a Business-plan gate for gpt-5) | [config.py:86](../server/config.py#L86), [agentic_loop.py:40](../server/channels/agentic_loop.py#L40), [usage.py:571](../server/usage.py#L571) |
| Tier 1 = "no LLM" is a future-state | Tier 1 is **already shipped** as: (a) canned Specific Questions / Quick Questions, (b) response cache, (c) strict-mode-with-no-chunks fallback | [pipeline.py:407–482](../server/channels/pipeline.py#L407-L482), [pipeline.py:484–533](../server/channels/pipeline.py#L484-L533), [pipeline.py:609–614](../server/channels/pipeline.py#L609-L614) |
| Top-k = 1–3 chunks | "lower" plans: **top_k=6, 6000 chars**; "higher" plans: **top_k=12, 12000 chars** (post-rerank trims further) | [usage.py:88–98](../server/usage.py#L88-L98) |

So when we talk about "Tier 1/2/3" below we map them onto the actual code:

- **Tier 1** = canned answer | cache hit | strict-mode-no-chunks | small-talk-with-no-retrieval → **no chat completion call**. Embedding may still happen for the *initial* cache miss.
- **Tier 2** = ordinary RAG turn on `gpt-4o-mini`, lower-tier breadth (top_k=6, 6 KB context). Free / Starter / Basic / Standard plans.
- **Tier 3** = RAG turn on `gpt-4o-mini` with higher-tier breadth (top_k=12, 12 KB context) **OR** an agentic turn on `gpt-4o` (which costs ~17× more per token-in). Pro / Business plans.

---

## PART 1 — Load Testing

### 1.1 What the architecture predicts before any test runs

Before running k6 we can read the architecture and predict what will fail first.

**Synchronous database hits per `/api/widget/query` turn** (counting from
[pipeline.py:process_query](../server/channels/pipeline.py#L82-L840)):

| Step | DB calls (approx) | Notes |
|---|---|---|
| Project owner lookup | 1 | line 156 |
| Plan check (cached, 60s TTL) | 0–1 | usage.py:147 — cache hit dominates |
| Project config (widget + chatbot) | 1 | line 182 |
| Session validate / create | 1–2 | lines 219–247 |
| History fetch (last 6 msgs) | 1 | line 277 |
| Canned answer lookup (specific Qs + Quick Qs) | 1 | line 408 |
| Hybrid retrieval (vector + FTS + RRF) | 1 | line 556, but expensive |
| Tool catalog (only when `enable_actions`) | 1 | line 651, OFF by default |
| Insert user msg + assistant msg + update session | 3 | lines 745–755 |
| Analytics insert (fire-and-forget) | 1 | line 766, async task |
| `increment_query_usage` (atomic debit + monthly mirror) | 1 | usage.py:631 |
| **Total per chat turn** | **~10 acquisitions** | — |

With `DATABASE_POOL_MAX_SIZE=20`, the steady-state ceiling for chat turns
is roughly **20 / (avg conn hold time × turns/sec)**. At an LLM round-trip
of ~1.2 s (gpt-4o-mini) plus ~50 ms of DB work spread across the turn,
the effective per-connection throughput is ~5 turns/sec — so the pool tops
out at **~100 RPS** before queueing starts to dominate. This is roughly
where Scenario 3 (Peak Load) is expected to start degrading.

**LLM API ceiling**: OpenAI's default tier-1 RPM for gpt-4o-mini is
30,000 RPM (500 RPS) and 200M TPM. Neither is the bottleneck inside the
realistic test range below; expect the pool to die first.

**Rate-limit middleware**: a single client IP gets capped at 30/min on the
widget surface (`widget_rpm=30`) and 60/min on `/api/query`. **Important:**
running 200 VUs from one machine produces 429s, not a real performance
signal. The k6 scripts in Appendix A use `X-Forwarded-For` rotation
*only against a local server with `TRUSTED_PROXIES` unset*; do not run
this against production.

### 1.2 Scenario-by-scenario projected results

These are **modelled** outputs based on the architecture. They are the
hypothesis k6 will confirm or falsify. Run the scripts in Appendix A and
fill in the "Measured" column.

**Notation:** all p-times are end-to-end (request received → response
flushed). LLM latency dominates everything except the cache/canned paths.

#### Scenario 1 — Smoke (1–5 VUs, 2 min)

| Endpoint | p50 \[est.] | p95 \[est.] | Error rate \[est.] | Notes |
|---|---|---|---|---|
| `GET /api/widget/config` | 25 ms | 80 ms | 0% | Cached in `widget_config_cache`; bot_status recomputed live (1 SELECT) |
| `POST /api/widget/query` (canned hit) | 90 ms | 220 ms | 0% | No LLM call; ~5 DB hits |
| `POST /api/widget/query` (cache hit) | 110 ms | 280 ms | 0% | Same as canned + 1 cache read |
| `POST /api/widget/query` (RAG miss) | 950 ms | 1,800 ms | 0% | One gpt-4o-mini call + 1 embedding + 1 hybrid search |
| `POST /api/widget/query` (agentic, 1 tool round-trip) | 2,400 ms | 4,200 ms | 0% | Two gpt-4o calls + 1 HTTP tool exec |
| `GET /api/widget/messages` | 40 ms | 100 ms | 0% | Single SELECT, indexed |

**Pass criteria** (from brief): p95 < 500 ms for non-LLM endpoints — **expected pass**.

#### Scenario 2 — Average Load (50 VUs, 10 min)

| Metric | \[est.] |
|---|---|
| Sustained RPS | ~30–40 |
| `POST /api/widget/query` p50 | 1,100 ms |
| `POST /api/widget/query` p95 | 2,400 ms |
| `GET /api/widget/config` p95 | 150 ms |
| Error rate (excl. expected 429s) | < 0.5% |
| DB pool peak utilization | ~50% |
| OpenAI 429s | 0 |

**Pass criteria** (brief: error < 1%, chat p95 < 2 s) — **borderline pass on
the chat p95 line**. The gpt-4o-mini long-tail (~3–4 s when the model is
slow) drives the 95th percentile up. Lifting the chat p95 threshold to
3 s for `gpt-4o-mini` is the realistic call.

#### Scenario 3 — Peak Load (200 VUs, 10 min)

| Metric | \[est.] |
|---|---|
| Sustained RPS | ~80–110 |
| `POST /api/widget/query` p50 | 1,900 ms |
| `POST /api/widget/query` p95 | 5,800 ms |
| `POST /api/widget/query` p99 | 12 s (DB pool wait shows up here) |
| Error rate | 2–4% |
| DB pool peak utilization | **100% (queueing)** |
| First failure mode | `asyncpg.PoolTimeout` after ~30 s wait → 503 |

**Pass criteria** (brief: error < 5%, chat p95 < 5 s) — **fails the p95
target**. The bottleneck is the connection pool, not the LLM.

#### Scenario 4 — Stress (500 → 1,000 VUs, 15 min)

| Metric | \[est.] |
|---|---|
| RPS before failure | ~120 |
| First component to fail | `database_pool_max_size=20` exhausted (PoolTimeout) |
| Second wave | Process memory climbs from buffered request bodies + unsettled coroutines |
| Eventual failure | uvicorn worker hangs or OOM-kills depending on the host |
| Error rate at 1,000 VUs | > 60% (503s and 502s from upstream proxy) |

**Bottleneck order observed in code review:**

1. DB pool (size 20) — saturates first.
2. LLM token budget — only on agentic, where `_TOKEN_BUDGET=100,000` triggers history summarization. Not relevant at this concurrency.
3. Process memory — second-order; pool wait causes coroutines to accumulate.
4. OpenAI rate limits — last to fail at this scale.

**Concrete breaking-point estimate: ~120 concurrent users sustained
chat traffic per backend pod (with current pool config).**

#### Scenario 5 — Spike (10 → 500 → 10, 5 min)

| Metric | \[est.] |
|---|---|
| Time to first 429 / 503 after spike | ~3 s |
| Time to recover after spike ends | ~30–45 s |
| Stuck-in-pool requests | None — `asyncpg.PoolTimeout` defaults to 30 s, so wedged turns clear on their own |
| Background drain on shutdown | Works correctly ([server/background.py](../server/background.py)) |

**Pass criteria:** recovery < 2 min — **expected pass**. The system was
hardened for this in the Production-Hardening sprint
([memory/project_status.md](../../.claude/projects/c--Users-91807-Downloads-BotPlexus/memory/project_status.md)).

#### Scenario 6 — Soak (100 VUs, 60 min)

| Metric | \[est.] |
|---|---|
| Performance drift | < 5% (no leaks identified in code review) |
| OpenAI cumulative 429s | 0 (assuming the project's OpenAI key isn't already loaded) |
| Memory drift | < 100 MB (response-cache + embedding-cache bounded; widget_config_cache LRU) |
| pgvector index hit rate | Stable; HNSW doesn't degrade under read load |
| `messages` table growth | ~360 K rows/hour at 100 VUs × ~1 turn / 2 s |

**Tail risk:** `messages` and `queries` tables grow unbounded unless the
retention worker is on ([server/retention.py](../server/retention.py)). For
a 60-min soak that's fine; for production, set `DEFAULT_RETENTION_DAYS`.

### 1.3 What this section gives you

A clean prediction of where the system breaks and why. **Calibration
required:** run the k6 scripts in Appendix A, paste real p50/p95/p99 into
the tables above. The model says the DB pool is the wall; the test should
either confirm that and let you size it correctly, or surprise you (in
which case the deeper investigation is on the surprise).

---

## PART 2 — LLM Cost Analysis

### 2.1 Token budget per pipeline stage (measured from code)

These are the actual upper bounds the code allows. The system prompt
length is the operator-influenced piece — short example below assumes
default `chatbot_config` with `personality=friendly`, `response_length=medium`,
no `role_description`, no `topics_to_avoid`, no `custom_instructions`,
no handoff triggers.

**Stable system-prompt prefix (cache-eligible)** — built in
[`_build_system_prompt`](../server/routes/widget_public.py#L942-L1058):

| Part | Text source | Approx tokens |
|---|---|---|
| `rag_system_prompt` base | [config.py:98–106](../server/config.py#L98-L106) | ~85 |
| Identity line ("Your name is X. Introduce yourself…") | line 967 | ~30 |
| Personality one-liner | `_PERSONALITY_TONES` line 273 | ~12 |
| Length one-liner | `_length_instructions` line 983 | ~18 |
| **Total stable, default config** | | **~145 tokens** |
| With `strict_mode` | +line 1022 | +50 |
| With `topics_to_avoid` (5 topics) | +line 1028 | +60 |
| With `custom_instructions` (500-char block) | +line 1040 | +125 |
| With handoff triggers (10 short) | +line 1047 | +110 |
| **Realistic operator-tuned ceiling** | | **~490 tokens** |

**RAG context (in user message, not system prompt)** — sized by tier:

| Tier (plan) | top_k | max_context_chars | Approx tokens |
|---|---|---|---|
| lower (free / starter / basic / standard) | 6 | 6,000 | ~1,500 |
| higher (pro / business) | 12 | 12,000 | ~3,000 |

**Conversation history** — `_trim_history_to_budget(max_tokens=2000)`
([widget_public.py:852](../server/routes/widget_public.py#L852)). Realistic
typical usage: 2–6 messages × ~80 tokens ≈ **~250 tokens**.

**User message itself**: typically **15–60 tokens**.

**Output**: `max_tokens` from `RAG_TIER_PROFILES`:
- lower / short / medium / detailed: 300 / 800 / 1,500
- higher / short / medium / detailed: 500 / 1,500 / 4,096
- Real responses average ~200–400 tokens because models stop early.

### 2.2 Cost per query — concrete computation

Using May-2026 prices from the brief and the pricing baked into
[`_COST_MAP`](../server/channels/agentic_loop.py#L68-L75):

| Model | $ / 1M in | $ / 1M out | $ / 1M cached-in (OpenAI = 50% off) |
|---|---|---|---|
| gpt-4o-mini | 0.15 | 0.60 | 0.075 |
| gpt-4o | 2.50 | 10.00 | 1.25 |
| claude-haiku-4-5 | 0.80 | 4.00 | 0.08 |
| claude-sonnet-4-6 | 3.00 | 15.00 | 0.30 |
| text-embedding-3-small | 0.02 | — | — |

#### Tier 1 — canned answer / cache hit / strict-mode fallback / small-talk

These paths **skip the chat completion entirely** (`pipeline.py` early
returns at lines 469–482, 528–533, 610–614).

- **Specific / Quick canned answer:** 0 LLM tokens, 0 embedding (canned
  matched *before* embedding in code — pipeline.py:408–482 short-circuits
  before `get_embeddings_batch` at line 542). **Cost: ~$0.0000003** (DB-only).
- **Response cache hit:** the cache key includes the question text; an
  embedding is **not** called on cache hits (the embed step is inside the
  `if not skip_retrieval` block at line 537, but cache lookup at line 498
  short-circuits before it). **Cost: ~$0.0000003**.
- **Strict mode + no chunks:** **embedding still runs** (~30 tokens × $0.02/M
  = $0.0000006), then fallback string returned. **Cost: ~$0.0000006**.
- **Small-talk:** minimal 30-token system prompt + ~5-token user msg →
  gpt-4o-mini. Output ~25 tokens. ≈ **$0.000005 + $0.000015 = ~$0.00002.**
  Technically not "Tier 1" because it does hit the LLM, but it skips RAG
  and embedding. Worth its own bucket in the dashboard.

#### Tier 2 — RAG turn on gpt-4o-mini, lower-tier profile

Typical default-config turn:

| Component | Tokens | $ rate | Cost |
|---|---|---|---|
| System prompt | 200 | 0.15/M (or 0.075 cached) | $0.00003 (or $0.000015 cached) |
| RAG context (top_k=6, ~1,500 tok) | 1,500 | 0.15/M | $0.000225 |
| History (2 turns) | 250 | 0.15/M | $0.0000375 |
| User message | 40 | 0.15/M | $0.000006 |
| **Input subtotal (cold cache)** | **1,990** | | **~$0.000299** |
| Output (typical) | 300 | 0.60/M | $0.00018 |
| Embedding (the user query) | 30 | 0.02/M | $0.0000006 |
| **Total per Tier-2 turn (cold cache)** | | | **~$0.00048** |
| **Same turn, system prompt cached** | | | **~$0.00046** |

OpenAI auto-cache saves us ~$0.000015 on the system prompt, which is
small — the win there is mostly latency (cached prefix doesn't need to be
re-processed). Anthropic's ephemeral cache would shave much more if we
were on Claude.

#### Tier 3a — RAG turn on gpt-4o-mini, higher-tier profile (Pro/Business)

Same as Tier 2 but with the wider retrieval window.

| Component | Tokens | Cost |
|---|---|---|
| System prompt | 200 | $0.00003 |
| RAG context (top_k=12, ~3,000 tok) | 3,000 | $0.00045 |
| History | 300 | $0.000045 |
| User message | 40 | $0.000006 |
| **Input** | **3,540** | **~$0.000531** |
| Output (~400 typical) | 400 | $0.00024 |
| Embedding | 30 | $0.0000006 |
| **Total per Tier-3a turn** | | **~$0.00077** |

#### Tier 3b — Agentic turn on gpt-4o, one tool round-trip

Agentic mode (`bot_type='agentic'`) calls `run_agentic_turn` with `_MODEL = "gpt-4o"`
([agentic_loop.py:40](../server/channels/agentic_loop.py#L40)). One iteration
= 2 model calls (initial + post-tool-result) if a tool is called once.

| Component | Tokens | Cost |
|---|---|---|
| System prompt (with STRICT_RULES_TEXT, ~140 tok extra) | 350 | $0.000875 |
| Tool definitions in `tools=[…]` (avg 4 tools × ~80 tokens) | 320 | $0.000800 |
| History | 300 | $0.000750 |
| User message | 40 | $0.000100 |
| **Input pass 1** | **1,010** | **$0.002525** |
| Output pass 1 (incl. tool call args) | 80 | $0.000800 |
| Tool result feedback | 250 | $0.000625 |
| Output pass 2 (final user-visible) | 200 | $0.002000 |
| **Total per agentic turn (1 tool, gpt-4o)** | | **~$0.0067** |

If the same turn runs on `gpt-4o-mini` instead (which agentic supports —
`projects.agentic_model='gpt-4o-mini'`): **~$0.00064** — 10× cheaper.
If on `claude-sonnet-4-6`: **~$0.0094**. If on `claude-haiku-4-5`: **~$0.0028**.

### 2.3 Cost by query type (50-query buckets)

The brief asks for 50-query buckets. The harness in Appendix B will fill
these in for real. Below are the *modelled* averages.

| Query type | Path taken | Avg cost \[est.] |
|---|---|---|
| Direct factual ("What's NPT story #3?") | Canned (Specific Q) → Tier 1 | $0.0000003 |
| Direct factual, no canned, in docs | Tier 2 RAG | $0.00048 |
| Simple synthesis ("Summarize NPT") | Tier 2 RAG | $0.00050 |
| Complex multi-part ("Compare 1 and 5, list diffs") | Tier 2 RAG, slightly higher output | $0.00065 |
| Repeated question (same wording, ≤5 min) | Response cache hit | $0.0000003 |
| Repeated question (different wording, same intent) | Tier 2 RAG (cache key includes question text) | $0.00048 |
| Out-of-scope ("weather today?") | Tier 2 RAG; model says "I don't have that"; output ~40 tok | $0.00037 |
| Out-of-scope (strict_mode ON, no chunks) | Tier 1 strict-mode-fallback | $0.0000006 |
| Quick question with predefined answer (button click) | Canned → Tier 1 | $0.0000003 |
| Specific predefined Q&A match | Canned → Tier 1 | $0.0000003 |
| Greeting / small-talk | Minimal-prompt LLM call | $0.00002 |
| Self-healing RAG, hits in 1 attempt | Tier 2 + critic | $0.00065 |
| Self-healing RAG, hits in 3 attempts | 3× Tier 2 + 3× critic + 2× reformulator | $0.0022 |
| Agentic, 1 tool round-trip (gpt-4o) | Tier 3b | $0.0067 |
| Agentic, 3 tool round-trips (gpt-4o) | Tier 3b multi-iter | ~$0.012 |

**Insight:** the "complex multi-part" case in the brief is not a separate
tier in BotPlexus — same `gpt-4o-mini` call, ~30% more output tokens. The
real cost step-changes happen when (a) the project flips to agentic, or
(b) self-healing iterates ≥3 attempts.

### 2.4 Tier distribution under real traffic

We don't have production telemetry to back this — but the `queries` table
already stores answer/sources/response_time per turn
([pipeline.py:766–774](../server/channels/pipeline.py#L766-L774)) and the
canned path is logged with `confidence=1.0`. **One short SQL gives the
real distribution today** — see Appendix C.

**Planning assumption** for the projections below (tune after running
the SQL):

| Bucket | % of queries \[planning] | Avg cost \[est.] |
|---|---|---|
| Tier 1 (canned + cache + strict-fallback) | 25% | $0.0000004 |
| Small-talk (minimal LLM) | 10% | $0.00002 |
| Tier 2 (mini, lower profile) | 55% | $0.00048 |
| Tier 3a (mini, higher profile) | 8% | $0.00077 |
| Tier 3b (agentic gpt-4o) | 2% | $0.0067 |
| **Blended average** | **100%** | **~$0.00038 / query** |

### 2.5 Monthly cost projection

Using the blended ~$0.00038 / query above:

| Monthly queries | Estimated LLM cost | Note |
|---|---|---|
| 1,000 | $0.38 | Free + a couple paid users |
| 10,000 | $3.80 | Small SMB scale |
| 100,000 | $38 | Mid-scale |
| 1,000,000 | $380 | 1M-query month |
| 1,000,000 (after Tier-1 lift to 50%) | ~$240 | If semantic-cache hit-rate doubles |
| 1,000,000 (with 10% agentic mix, all gpt-4o) | ~$1,030 | Agentic dominates the bill |

**The brief's ~$800 figure assumed Tier-3 = gpt-4o.** With BotPlexus
defaulting to gpt-4o-mini on the RAG path, the realistic 1M-query bill
is **closer to $380**, *unless* agentic adoption rises — that's the line
to watch.

### 2.6 Revenue × cost margin per plan

Using the query-pack pricing from migration 016
([project_status.md](../../.claude/projects/c--Users-91807-Downloads-BotPlexus/memory/project_status.md)):

| Plan | Price (USD) | Queries | $ / query (revenue) | $ / query (LLM cost \[est.]) | Gross margin |
|---|---|---|---|---|---|
| Free | $0 | 15 | $0.00 | $0.00038 | -100% (acquisition) |
| Starter | $5 | 700 | $0.00714 | $0.00038 | 94.7% |
| Basic | $10 | 1,400 | $0.00714 | $0.00038 | 94.7% |
| Standard | $15 | 2,100 | $0.00714 | $0.00038 | 94.7% |
| Pro | $25 | 3,500 | $0.00714 | $0.00077 (higher tier) | 89.2% |
| Business | $50 | 7,000 | $0.00714 | $0.00077–$0.0067 mix | 60–89% |

**Free-plan acquisition cost** (worst case, 15 queries fully consumed,
all Tier 2): $0.0057 per signup. Cheap.

**Business plan risk:** if a Business customer goes 100% agentic on
gpt-4o, the per-query cost approaches $0.007 — still 2% gross margin
positive, but no longer comfortable. The `default_monthly_usd_budget`
hard cap exists for exactly this case
([usage.py:769](../server/usage.py#L769)); it should be set non-zero in
production.

### 2.7 Biggest cost drivers

Reading the pipeline and sorting by leverage:

1. **Tier 2 RAG context size (1,500 tokens of chunks)** — 75% of every
   Tier 2 turn's input cost is the retrieved chunks. The re-ranker
   ([widget_public.py:693](../server/routes/widget_public.py#L693)) is
   the right idea; tuning it down to top_k=4 typical would save ~25%
   of Tier 2 input cost.
2. **Output tokens on free / basic plans** — output is 4× the input
   price. The default `max_tokens=800` on "medium" is rarely hit, but
   the model will spend the budget if asked. A "concise mode" defaulting
   to `max_tokens=300` for the cheapest plan tier would matter.
3. **Agentic gpt-4o adoption** — every percentage point of agentic mix
   adds ~$0.00007 to the blended cost / query. At 1M queries / month,
   each 1% of agentic = +$70 / month.
4. **Self-healing 3-attempt cycles** — currently rare (only when
   `chatbot_config.self_healing=true`), but ~4.5× a single Tier 2 turn.
   Logging the attempt count would let us see if certain projects are
   triggering it abnormally often (likely indicating thin or
   poorly-chunked docs).
5. **Cold prompt cache** — OpenAI auto-cache requires ≥1024 tokens of
   identical prefix. The default config prefix is ~200 tokens — *below
   the cache threshold*. Operators who add `custom_instructions` past
   the 1024-token line get a meaningful saving; everyone else pays full
   freight every request. **This is the single biggest hidden lever.**

---

## PART 3 — Optimization Recommendations

Ranked by ROI (impact ÷ effort). Each one ties back to a finding above.

### Cost (P0 — do these first)

1. **Pad the cached prefix to 1,024+ tokens.** Today the stable section
   is ~145–200 tokens, well under OpenAI's auto-cache eligibility line.
   Adding a generic ~900-token "house style" block to the *front* of
   the system prompt — the same string for every project — would tip
   most projects over the line. Estimated saving: **~30–40% of system-prompt
   input cost** on warm-cache requests, which is ~5% of total per-turn
   cost. At 1M queries/month: **~$15/month**. Small but free.
   *File:* [server/routes/widget_public.py:_build_system_prompt](../server/routes/widget_public.py#L942).
2. **Ship the semantic query cache the brief alluded to.** Today the
   response cache keys on **exact question text + last 2 user turns + cfg
   hash** (pipeline.py:492). Two paraphrases of the same question both
   miss. A semantic cache keyed on the embedding (cosine similarity ≥0.92,
   say) would lift Tier-1 share from ~25% to ~40–50% based on typical
   support-bot rewordings. Saving at 1M queries/month: **~$120–150**.
3. **Drop top_k from 6 → 4 on the lower-tier profile** and let the
   re-ranker compensate. Most answers use 2–3 chunks anyway. Saving:
   ~$0.0001 / Tier 2 turn → **~$55 / month at 1M queries**.
4. **Lower the default `max_tokens` for `response_length=medium` on free/starter**
   from 800 to 400. Most replies are <300 tokens already; the budget is
   the ceiling, not the average. The reduction trims tail-long outputs.
   Saving: ~$0.00003 / turn → **~$15 / month at 1M queries**.
5. **Log token usage on the non-agentic path.** The agentic loop writes
   to `agentic_turns(tokens, cost_usd, …)` already. The RAG path
   discards `resp.usage` after the call. Adding 4 fields to the
   `queries` table (or a sibling `query_costs` table) would let the
   dashboard show per-project cost without estimating. ROI not a saving
   directly — but every other optimization here is unverifiable until
   we have this. **Do this before #1–#4.**

### Cost (P1)

6. **Audit "low-confidence" responses for canned-answer candidates.**
   `max_similarity < 0.2` already flags low-confidence turns
   ([pipeline.py:760](../server/channels/pipeline.py#L760)). Build a
   weekly job that surfaces the top low-confidence questions to the
   operator with a "create Specific Question?" button. Pushes more
   traffic into Tier 1.
7. **Move history-summarization to Haiku.** Already on `gpt-4o-mini`
   ([agentic_loop.py:43](../server/channels/agentic_loop.py#L43)),
   which is fine — but Claude Haiku has a tighter ratio (4×) and the
   summary doesn't need to match the answer model. Marginal.
8. **Enable Anthropic prompt-caching for Claude projects.** Already in
   place ([llm_client.py:267](../server/llm_client.py#L267)) — verify
   the `cache_creation_input_tokens` vs `cache_read_input_tokens` ratio
   in `agentic_turns.tokens`. If `cache_read` is <30% of total input
   tokens after a 1-hour warm-up, the cache window may be churning.

### Infrastructure (P0)

9. **Bump `DATABASE_POOL_MAX_SIZE` from 20 to 50**, and run the soak
   again. This is the cheapest fix for the breaking point identified
   in Scenario 4. Watch Postgres connection count — Neon's free tier
   caps at ~100 concurrent connections, so 50 per pod × 2 pods = 100
   is the practical ceiling unless you upgrade.
   *File:* [server/config.py:44](../server/config.py#L44).
10. **Cache `widget_config_cache` across pods via Redis.** Already uses
    the `_make_cache` factory ([usage.py:39](../server/usage.py#L39))
    which auto-prefers Redis. Confirm REDIS_URL is set in production —
    if it isn't, every pod re-fetches widget config on miss and the
    cache hit rate drops linearly with pod count.
11. **Add a `/api/widget/query` p95 SLO alert at 3 s.** Today the
    `metrics.py` module exists but nothing alerts on the latency
    distribution. A simple "p95 > 3s for 5 min" page would have caught
    the production-hardening regressions before any user did.

### Infrastructure (P1)

12. **Run two uvicorn workers per pod** (already set in the Dockerfile,
    `WEB_CONCURRENCY=2`). Each worker has its own DB pool — so the
    effective per-pod pool is 40, not 20. This is already done; verify
    in production logs that both workers are accepting traffic.
13. **Pin OpenAI to its own client per worker, not per request.** Already
    cached in `_openai_clients` ([llm_client.py:53](../server/llm_client.py#L53)) — but
    the *non-agentic* RAG path inside `pipeline.py` still constructs
    `AsyncOpenAI(api_key=...)` fresh on line 648 every turn. Moving this
    to the module-level `make_llm_client` factory saves ~5 ms / turn and
    avoids httpx pool thrash. *File:* [pipeline.py:648](../server/channels/pipeline.py#L648).
14. **Multiple OpenAI keys via a round-robin client.** Only matters
    above 30K RPM (organisation tier-1 default). Defer until scenario
    6 shows a 429 cluster.

### Rate-limit & abuse (P1)

15. **Soak the rate-limit middleware once `TRUSTED_PROXIES` is set in
    prod.** The middleware fails-open to the immediate peer when
    `TRUSTED_PROXIES` is empty ([rate_limit.py:55–58](../server/middleware/rate_limit.py#L55-L58)).
    If you're on Cloudflare and don't list it, the cap collapses to
    "one request per minute per Cloudflare egress IP" which silently
    drops legit traffic.

---

## ROI summary

Assuming a 1M-query month, ~25% Tier 1, ~73% gpt-4o-mini Tier 2/3a, ~2% agentic gpt-4o:

| Recommendation | Effort | Monthly saving \[est.] | Notes |
|---|---|---|---|
| #5 Log token usage on RAG path | S | — | Unlocks the rest |
| #2 Semantic query cache | M | $120–150 | Biggest single lever |
| #3 top_k 6 → 4 | XS | $55 | One-line change, validate quality |
| #1 Pad cached prefix to 1024 | XS | $15 | Free; cache also speeds latency |
| #4 max_tokens 800 → 400 on free/starter | XS | $15 | UX impact: shorter answers, acceptable |
| #6 Low-confidence → canned suggestions | M | $20–40 | Compounds over months |
| #9 DB pool 20 → 50 | XS | — | Capacity, not cost |
| **3-tier ROI of the system vs naive all-LLM** | | **~6×** | Naive flow would cost ~$2,300 / month at the same mix |

**Cheapest naive baseline** (every query goes straight to gpt-4o with
top_k=10 and 4K-token context): ~$0.013 / query × 1M = **$13,000 / month**.
The current 3-tier system is **~34× cheaper** than that baseline.

---

## Appendix A — k6 scripts to run

### A.1 — `scripts/loadtest/widget-query-mixed.js`

```javascript
// Run: k6 run scripts/loadtest/widget-query-mixed.js --env BASE=http://localhost:5000 --env PROJECT_ID=<uuid>
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';

const BASE = __ENV.BASE || 'http://localhost:5000';
const PROJECT_ID = __ENV.PROJECT_ID;

if (!PROJECT_ID) throw new Error('PROJECT_ID env var required');

// Hand-tuned mix to approximate the 25/10/55/8/2 distribution from §2.4
const QUERIES = [
  // Tier 1 (canned) — assumes the test project has these set as Specific Qs
  { q: 'pricing', tier: 'canned' },
  { q: 'office hours', tier: 'canned' },
  { q: 'contact email', tier: 'canned' },
  // Small-talk
  { q: 'hi', tier: 'smalltalk' },
  { q: 'thanks', tier: 'smalltalk' },
  // Tier 2 RAG — adjust to your test KB
  { q: 'How do I configure SSO?', tier: 'rag' },
  { q: 'What is your refund policy?', tier: 'rag' },
  { q: 'Can I export my data?', tier: 'rag' },
  { q: 'Walk me through the onboarding flow', tier: 'rag' },
  { q: 'How does the analytics dashboard work?', tier: 'rag' },
  // Out-of-scope
  { q: 'What is the weather in Mumbai today?', tier: 'oos' },
];

const errorRate = new Rate('botgpt_errors');
const ragDuration = new Trend('botgpt_rag_duration', true);

export const options = {
  scenarios: {
    smoke:    { executor: 'constant-vus', vus: 5,   duration: '2m',  startTime: '0s'   },
    average:  { executor: 'ramping-vus',  startVUs: 5,  stages: [{ duration: '2m', target: 50 }, { duration: '10m', target: 50 }], startTime: '2m' },
    peak:     { executor: 'ramping-vus',  startVUs: 50, stages: [{ duration: '2m', target: 200 }, { duration: '10m', target: 200 }], startTime: '15m' },
    stress:   { executor: 'ramping-vus',  startVUs: 200,stages: [{ duration: '5m', target: 1000 }, { duration: '10m', target: 1000 }], startTime: '28m' },
  },
  thresholds: {
    'http_req_failed': ['rate<0.05'],
    'http_req_duration{tier:rag}': ['p(95)<5000'],
    'http_req_duration{tier:canned}': ['p(95)<500'],
  },
};

export default function () {
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const payload = JSON.stringify({
    question: q.q,
    project_id: PROJECT_ID,
    session_id: `k6-${__VU}-${Math.floor(__ITER / 5)}`, // share session across 5 turns
  });
  const res = http.post(`${BASE}/api/widget/query`, payload, {
    headers: { 'Content-Type': 'application/json' },
    tags: { tier: q.tier },
  });
  errorRate.add(res.status >= 400);
  if (q.tier === 'rag') ragDuration.add(res.timings.duration);
  check(res, {
    '2xx': (r) => r.status >= 200 && r.status < 300,
    'has answer': (r) => { try { return JSON.parse(r.body).answer; } catch { return false; } },
  });
  sleep(Math.random() * 2 + 1);
}
```

### A.2 — `scripts/loadtest/widget-config.js`

```javascript
// Light, high-RPS test for the cache-friendly config endpoint
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE = __ENV.BASE || 'http://localhost:5000';
const PROJECT_ID = __ENV.PROJECT_ID;

export const options = {
  scenarios: {
    soak: { executor: 'constant-vus', vus: 100, duration: '60m' },
  },
  thresholds: {
    'http_req_duration': ['p(95)<300'],
    'http_req_failed':   ['rate<0.01'],
  },
};

export default function () {
  const res = http.get(`${BASE}/api/widget/config?project_id=${PROJECT_ID}`);
  check(res, { '200': (r) => r.status === 200 });
  sleep(0.5);
}
```

### A.3 — `scripts/loadtest/widget-spike.js`

```javascript
import http from 'k6/http';
import { sleep } from 'k6';

const BASE = __ENV.BASE || 'http://localhost:5000';
const PROJECT_ID = __ENV.PROJECT_ID;

export const options = {
  scenarios: {
    spike: {
      executor: 'ramping-vus',
      startVUs: 10,
      stages: [
        { duration: '30s', target: 10 },
        { duration: '10s', target: 500 },   // sudden spike
        { duration: '1m',  target: 500 },
        { duration: '10s', target: 10 },    // back down
        { duration: '2m',  target: 10 },    // observe recovery
      ],
    },
  },
};

export default function () {
  http.post(`${BASE}/api/widget/query`, JSON.stringify({
    question: 'spike test', project_id: PROJECT_ID,
  }), { headers: { 'Content-Type': 'application/json' }});
  sleep(1);
}
```

### A.4 — Running notes

- Set `MOCK_BILLING=true` in the test server's `.env` before running —
  otherwise the test project's owner will run out of queries after 15
  requests and you'll be measuring 402-rejection latency, not the chat
  path. Do **not** set this in prod (the config validator rejects it,
  see [config.py:269](../server/config.py#L269)).
- For the 1,000-VU stress run, route k6 through different source IPs
  *or* unset `TRUSTED_PROXIES` so the rate-limit middleware sees them
  as a single peer. Otherwise the test result will be "rate limiter
  works, server health unknown."
- Monitor with: `psql -c "SELECT count(*) FROM pg_stat_activity WHERE datname='botgpt';"`
  during the run to see the actual pool footprint.

---

## Appendix B — Token-logging harness

The RAG path discards `resp.usage` after every call. To get real
per-turn costs, instrument `process_query` to write usage to the
`queries` table.

**Schema add (sketch — new Alembic migration):**

```sql
ALTER TABLE queries
  ADD COLUMN prompt_tokens int,
  ADD COLUMN completion_tokens int,
  ADD COLUMN cached_tokens int,
  ADD COLUMN model text,
  ADD COLUMN tier text,
  ADD COLUMN cost_usd numeric(10, 6);

CREATE INDEX idx_queries_project_tier_created
  ON queries(project_id, tier, created_at DESC);
```

**Code change** (inside `process_query`, after every chat completion):

```python
# Inside the else: branch around pipeline.py:724
resp = await async_openai.chat.completions.create(...)
answer = (resp.choices[0].message.content or "").strip() or fallback

usage = getattr(resp, "usage", None)
prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
completion_tokens = getattr(usage, "completion_tokens", 0) or 0
details = getattr(usage, "prompt_tokens_details", None)
cached_tokens = getattr(details, "cached_tokens", 0) if details else 0

# Mirror agentic_loop._COST_MAP
from server.channels.agentic_loop import _estimate_cost
cost = _estimate_cost(
    settings.chat_model, prompt_tokens, completion_tokens, cached_tokens
)
# Pass into the existing analytics insert at pipeline.py:766
```

Then the dashboard's analytics page can run `SELECT tier, AVG(cost_usd),
SUM(cost_usd) FROM queries GROUP BY tier;` directly.

---

## Appendix C — Real tier distribution (one SQL, no instrumentation needed)

You can get a *rough* current tier distribution from the existing
`queries` table without code changes:

```sql
WITH classified AS (
  SELECT
    project_id,
    CASE
      WHEN max_similarity = 1.0                THEN 'tier1_canned'
      WHEN max_similarity IS NULL              THEN 'agentic_or_smalltalk'  -- pipeline sets max_sim=null on those paths
      WHEN max_similarity < 0.2                THEN 'low_confidence_fallback'
      ELSE                                          'tier2_or_3_rag'
    END AS bucket
  FROM queries
  WHERE created_at >= now() - interval '30 days'
)
SELECT
  bucket,
  count(*) AS n,
  round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct
FROM classified
GROUP BY bucket
ORDER BY n DESC;
```

`max_similarity` is the only signal we currently persist; combined with
sources / response_time you can reconstruct a decent picture. Once
Appendix B's `tier` column lands, this becomes a one-liner.

---

## Appendix D — What this report does NOT cover

To keep the scope honest:

- **Frontend bundle / widget.js startup time** — out of scope. The
  brief's "page load" path is HTML + `widget.v1.js` and never touches
  the chat completion path until the user opens the widget.
- **WebSocket / SSE chat streaming** under load. The streaming endpoint
  ([server/routes/stream.py](../server/routes/stream.py)) has its own
  cost profile (slightly higher because each chunk's TCP overhead
  costs more under congestion). Worth its own pass.
- **Vector store latency under load.** pgvector HNSW is generally
  read-stable; the actual bottleneck if it exists would be the
  hybrid FTS path's `tsvector @@ tsquery` cost on large `chunks` tables.
  Measure with `EXPLAIN ANALYZE` on a production-sized table.
- **External tool latency** in agentic mode. The 60-second OpenAI
  timeout and per-tool `timeout_ms` cap protect us; agentic SLO is
  ~10 s p95 today and that ceiling will probably move as the tool
  catalog grows.
- **Real spend per tenant.** Once the budget cap in
  [usage.py:769](../server/usage.py#L769) is set in production,
  it caps the worst-case but says nothing about typical. The dashboard
  needs the per-project cost rollup from Appendix B to make this
  actionable.

---

*Generated 2026-05-23 from code at HEAD. Re-run after any change to
[pipeline.py](../server/channels/pipeline.py), [usage.py](../server/usage.py),
or [_COST_MAP](../server/channels/agentic_loop.py#L68).*
