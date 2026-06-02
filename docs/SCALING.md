# BotPlexus — Scaling to 1,000 Concurrent Users

The code changes in the May 2026 cost-and-load pass took the single-pod
ceiling from ~120 → ~300 concurrent chat users. Getting to **1,000+**
requires infrastructure work that lives outside the repo. This document
is the runbook for the rest of the climb.

> **Reference:** [LOAD-AND-COST-ANALYSIS.md](./LOAD-AND-COST-ANALYSIS.md)
> for the architecture analysis that produced these numbers.

---

## Where we are now (after the May 2026 pass)

| Change | Where | Effect |
|---|---|---|
| `DATABASE_POOL_MAX_SIZE` 20 → 50 | [server/config.py](../server/config.py) | Per-worker pool ~3× larger |
| `WEB_CONCURRENCY=2` (already shipped) | [Dockerfile](../Dockerfile) | 2 workers per pod ⇒ 100 Postgres conns/pod |
| RAG `top_k` 6 → 4 + medium `max_tokens` 800 → 400 | [server/usage.py](../server/usage.py) | Smaller LLM payloads ⇒ shorter LLM latency ⇒ faster chair turnover |
| Module-level `AsyncOpenAI` client cache | [server/channels/pipeline.py](../server/channels/pipeline.py) | Removes per-request httpx pool setup |
| System prompt padded to ≥1024 tokens | [server/config.py](../server/config.py) | OpenAI auto-cache eligibility; ~50% off cached input tokens + faster TTFT |
| Per-turn token + cost logging | migration 022 + pipeline.py | Lets the dashboard prove the next round of optimizations works |

**Per-pod ceiling now: ~300 concurrent chat users** (estimated; calibrate
with the k6 scripts in [LOAD-AND-COST-ANALYSIS.md Appendix A](./LOAD-AND-COST-ANALYSIS.md)).

## What you need to add to reach 1,000

### 1. Postgres tier (NON-NEGOTIABLE)

100 connections per pod × multiple pods can blow past every managed
Postgres tier instantly. Pick one of these BEFORE adding pods:

| Option | Connection ceiling | Cost (May 2026) | When to pick |
|---|---|---|---|
| Neon Pro | 200 (autoscale to 10K via pooler) | ~$19/mo + usage | Default — Neon's PgBouncer-style pooler is built in |
| Neon Scale | 10K via pooler | ~$69/mo + usage | When p99 chat latency starts climbing |
| Self-managed Postgres + PgBouncer | Whatever your VM does | Hosting + ops | Only if you already run Postgres in-house |
| Supabase Pro | 240 direct / 200 pooler | ~$25/mo | Same shape as Neon Pro |

**Use the pooled connection string**, not the direct one. On Neon that
means the URL ending in `-pooler.{region}.aws.neon.tech`. PgBouncer
multiplexes thousands of app-side connections onto a small pool of real
Postgres backends — without it, every pod restart can momentarily exhaust
the connection limit and 503 every request.

### 2. Multiple app pods (horizontal scaling)

The per-pod ceiling is ~300 users. For 1,000 users you need **at least
4 pods** for headroom; 5–6 is comfortable.

```
1,000 users / 300 users-per-pod × 1.5 headroom multiplier = 5 pods
```

Where to deploy:
- **Railway / Render** — set replicas in dashboard. Easy.
- **Fly.io** — `fly scale count 5`. Use shared CPU 2× / 1GB minimum.
- **AWS ECS / Fargate** — desired_count=5 behind an ALB. CPU 1 vCPU, 2GB RAM per task.
- **Kubernetes** — `Deployment` with `replicas: 5`, HPA on CPU >70%.

**Health check:** point the load balancer at `GET /ready`
([server/routes/health.py](../server/routes/health.py)) — it returns 503
when the pool or OpenAI key is unhealthy, so unhealthy pods get pulled
out of rotation automatically.

### 3. Redis (cache and rate-limit sharing across pods)

With multiple pods, each pod has its own:
- `widget_config_cache` (LRU, in-memory)
- `query_cache` (LRU, in-memory)
- `embedding_cache` (LRU, in-memory)
- Rate-limit counters (`_ip_limiter`, in-memory fallback)

That means cache hit rates degrade linearly with pod count, and the
per-IP rate limit becomes a per-(IP, pod) limit instead — an attacker
hitting different pods sees N× the cap.

**Set `REDIS_URL` in production.** All four subsystems already detect it
and switch to Redis (see [server/cache.py](../server/cache.py) and
[server/middleware/rate_limit.py](../server/middleware/rate_limit.py)).
Use a managed Redis (Upstash, Railway Redis, AWS ElastiCache) sized for
~5K ops/sec at the 1,000-user mark; the smallest tier on any provider
is sufficient.

### 4. Load balancer + sticky sessions (NOT required)

Sessions in BotPlexus are stored in Postgres (`chat_sessions`), so any pod
can handle any user's next turn. Use a round-robin balancer — DO NOT
turn on sticky sessions; it concentrates load and defeats the point of
horizontal scaling.

If your provider exposes "long-lived connection affinity" (sometimes
called "consistent hashing on header"), point it at the streaming
endpoint (`/api/stream/*`) ONLY. Streaming chats need to land on the
pod that owns their generator coroutine.

### 5. `TRUSTED_PROXIES`

When you put a load balancer in front, BotPlexus must be told that the LB
is the trusted IP so it can read `X-Forwarded-For` correctly. Otherwise
every chat looks like it came from the LB's IP and the rate-limit
middleware turns into a denial-of-service against yourself.

```bash
# Cloudflare in front of Render, for example:
TRUSTED_PROXIES=10.0.0.0/8,172.16.0.0/12,103.21.244.0/22,103.22.200.0/22,...
```

See [server/middleware/rate_limit.py](../server/middleware/rate_limit.py)
for the resolution logic.

### 6. OpenAI rate limits

At 1,000 concurrent users, sustained chat RPS is ~300–500. OpenAI's
default tier-1 RPM for `gpt-4o-mini` is 30,000 (500 RPS) — you'll
brush against this on spikes. Two responses:

- **Raise your OpenAI tier.** Spend ≥$50 over 7 days to get to tier 2
  (5,000 RPM lift). At ~$400/mo of LLM spend you're tier 4+ within a
  week, comfortably above any realistic load.
- **Round-robin multiple OpenAI keys.** Useful only if you have hard
  rate-limit incidents that the dashboard time-series shows. Not worth
  doing pre-emptively.

The agentic path uses `gpt-4o` which has lower limits (10K RPM tier 1);
if agentic usage grows, watch its 429 rate specifically.

---

## Verification checklist

Before declaring 1,000-user capacity ready:

- [ ] `DATABASE_POOL_MAX_SIZE` shipped to all pods (default is 50 now).
- [ ] Postgres on a tier with ≥(pods × 100) connections; pooled URL in use.
- [ ] `REDIS_URL` set on all pods; `GET /ready` returns 200.
- [ ] `TRUSTED_PROXIES` set to LB CIDR; spoofed `X-Forwarded-For` is dropped (test by curl-ing with the header set to a fake IP and confirming the rate-limit bucket doesn't move).
- [ ] At least 5 pods running, all behind LB, all serving `/ready 200`.
- [ ] OpenAI tier ≥2 (5K RPM), or sustained LLM spend > $50 over the prior 7 days.
- [ ] k6 spike test from [LOAD-AND-COST-ANALYSIS.md Appendix A](./LOAD-AND-COST-ANALYSIS.md) holds 1,000 VUs for 10 minutes with error rate <5% and chat p95 <5s.

---

## What's still NOT solved at 1,000 users

Honest list of things that need their own pass before you go *meaningfully*
above 1,000:

- **`messages` table growth.** At 1K concurrent users you're producing
  ~30K rows/min on `messages`, ~30K/min on `queries`. Without the
  retention worker turned on (`DEFAULT_RETENTION_DAYS=30` or per-project
  `retention_days`), table size hurts vacuum and index bloat starts
  showing up in p99 latency after about a week.
- **`pgvector` rebuild on big tenants.** HNSW indexes work fine for
  reads; the issue is the periodic rebuild on bulk document upload.
  Time-box ingestion jobs for big customers off-peak.
- **Single Redis as SPOF.** Above ~5K concurrent users, switch to Redis
  Cluster or accept that a Redis outage takes the rate limit and the
  query cache offline (the code degrades to in-memory, which works,
  but pod-local).
- **Egress bandwidth on streaming.** SSE chats stream 200–500 tokens
  over 2–5 seconds. At 1K concurrent streamers that's noticeable; some
  providers throttle long-lived connections at the LB layer.
- **Single-region latency for global users.** BotPlexus is region-pinned to
  wherever Postgres lives. p95 from far-away users will be 400ms+ of
  pure network time on top of the in-region budget. Multi-region needs
  read-replicas + write-region routing, which is a separate project.

---

## Cost at this scale

Using the blended cost from
[LOAD-AND-COST-ANALYSIS.md §2.5](./LOAD-AND-COST-ANALYSIS.md):

- 1,000 concurrent users × ~1 turn / 6s × 8h/day × 30 days ≈ **~14.4M queries/month**
- LLM cost at $0.00038/query: **~$5,500/month**
- Infra (5 pods, Neon Pro, Redis): **~$200–400/month**
- Total: **~$5,700–6,000/month** in marginal cost to support 1,000 concurrent users at full burn.

The infra cost is rounding error compared to the LLM bill at this scale —
which is why the cost-optimization recommendations in
[LOAD-AND-COST-ANALYSIS.md §3](./LOAD-AND-COST-ANALYSIS.md) matter so
much more than the infra recommendations.

---

*Last updated 2026-05-23 alongside migration 022 and the pipeline.py
client-cache + token-logging changes.*
