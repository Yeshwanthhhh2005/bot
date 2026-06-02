# BotPlexus Observability

BotPlexus ships with a Prometheus + Grafana monitoring stack and optional Sentry error tracking.

## Quick start

```bash
# Start the app + monitoring stack together
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

| Service    | URL                        | Default credentials |
|------------|----------------------------|---------------------|
| Grafana    | http://localhost:3001      | admin / admin       |
| Prometheus | http://localhost:9090      | —                   |
| /metrics   | http://localhost:5000/metrics | —                |

Set `GRAFANA_PASSWORD` in `.env` to change the Grafana admin password before first run.

---

## Grafana

The **BotPlexus Overview** dashboard loads automatically on first login. It shows:

| Panel | What it tracks |
|---|---|
| HTTP Request Rate | Requests/s by method and path |
| HTTP Error Rate | 5xx responses as a fraction of total requests |
| Request Latency p50/p95/p99 | End-to-end response time percentiles |
| Active Sessions | Live chat sessions (gauge) |
| RAG Query Rate & Latency | /api/query + /api/chat throughput and p95 |
| Document Processing Errors | Failures by pipeline stage (parse/chunk/embed) |
| Embedding Latency p95 | OpenAI embedding batch times |
| Webhook Delivery Failures | Per-channel outbound webhook errors |

---

## Prometheus metrics

Application metrics exposed at `/metrics`:

| Metric | Type | Description |
|---|---|---|
| `botgpt_http_requests_total` | Counter | All HTTP requests (`method`, `path`) |
| `botgpt_http_errors_total` | Counter | HTTP 5xx responses (`status_class`) |
| `botgpt_http_request_duration_seconds` | Histogram | Request latency (`method`, `path`) |
| `botgpt_query_requests_total` | Counter | RAG query requests |
| `botgpt_query_duration_seconds` | Histogram | RAG query latency |
| `botgpt_document_processing_errors_total` | Counter | Doc pipeline failures (`stage`) |
| `botgpt_embedding_latency_seconds` | Histogram | OpenAI embedding batch latency |
| `botgpt_active_sessions` | Gauge | Active chat sessions |
| `botgpt_webhook_delivery_failures_total` | Counter | Webhook failures (`channel`) |

### Instrumenting new code

```python
from server.metrics import DOCUMENT_PROCESSING_ERRORS, EMBEDDING_LATENCY, ACTIVE_SESSIONS, WEBHOOK_DELIVERY_FAILURES
import time

# Document processing error
DOCUMENT_PROCESSING_ERRORS.labels(stage="embed").inc()

# Embedding latency
t0 = time.monotonic()
await embed_chunks(chunks)
EMBEDDING_LATENCY.observe(time.monotonic() - t0)

# Session lifecycle
ACTIVE_SESSIONS.inc()   # on session create
ACTIVE_SESSIONS.dec()   # on session close/expire

# Webhook failure
WEBHOOK_DELIVERY_FAILURES.labels(channel="slack").inc()
```

---

## Alert rules

Defined in `monitoring/alert_rules.yml`, evaluated every 15 s:

| Alert | Condition | Severity |
|---|---|---|
| `HighErrorRate` | 5xx rate > 5% for 2 min | warning |
| `HighP95Latency` | p95 latency > 5 s for 5 min | warning |
| `DocumentProcessingErrors` | > 0.1 errors/s for 5 min | warning |
| `WebhookDeliveryFailures` | > 0.05 failures/s for 5 min | warning |
| `DiskSpaceLow` | disk > 80% for 5 min | warning |
| `DiskSpaceCritical` | disk > 95% for 2 min | critical |

To route alerts to Slack/PagerDuty, add an Alertmanager service to `docker-compose.monitoring.yml` and configure the `alerting.alertmanagers` block in `monitoring/prometheus.yml`.

---

## Sentry

Set `SENTRY_DSN` in `.env` to enable Sentry error tracking.

```
SENTRY_DSN=https://xxx@oyyy.ingest.sentry.io/zzz
```

Behavior:
- **Development** (`ENVIRONMENT=development`): exceptions captured, transaction tracing disabled (`traces_sample_rate=0`).
- **Production** (`ENVIRONMENT=production`): exceptions captured + 10% of transactions traced (`traces_sample_rate=0.1`).
- Each event is tagged with `environment`.
- `request_id` correlation header is attached to every Sentry event.
- User ID is attached when available (set `request.state.user_id` in auth dependencies).

To tag user context in a route handler:

```python
import sentry_sdk
sentry_sdk.set_user({"id": str(current_user.id), "email": current_user.email})
```
