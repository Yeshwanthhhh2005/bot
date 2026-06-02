# BotPlexus

RAG-powered chatbot platform: upload FAQ/docs, embed into a vector DB, answer questions via GPT-4o.

## Stack

- **Frontend:** React (Vite) + TypeScript in `client/`
- **Backend:** Python FastAPI in `server/`
- **Database:** [Neon](https://neon.tech) Postgres (serverless, includes [pgvector](https://github.com/pgvector/pgvector))

---

## Backend (Phase 1 & 2)

### Requirements

- Python 3.10+
- **Neon** Postgres (recommended; free tier, pgvector included) or any Postgres with pgvector

### Setup

1. **Neon database** (recommended):
   ```bash
   cp .env.example .env
   # Edit .env: set DATABASE_URL from Neon Console → Connect → copy connection string (use pooled)
   ```
   See **[docs/NEON_SETUP.md](docs/NEON_SETUP.md)** for step-by-step Neon setup.
2. Or use a local Postgres with pgvector: set `DATABASE_URL` and run `CREATE EXTENSION vector;` in the DB.

2. Install dependencies and run the server:
   ```bash
   pip install -r requirements.txt
   python -m server.main
   # Or: uvicorn server.main:app --reload --host 127.0.0.1 --port 5000
   ```

### Endpoints

**Phase 1**
- `GET /health`, `GET /status` — `{ "status": "ok" }`
- `GET /api/health` — detailed health + DB connectivity (503 if DB down)
- `GET /api/projects` — list projects (default project seeded on first run)
- `GET /`, `GET /dashboard` — dashboard SPA (after `npm run build`)

**Phase 2**
- `POST /api/documents/upload` — upload file(s) (multipart). Body: form field `files` (PDF, DOCX, CSV, TXT; max 50MB each). Returns `[{ "id", "name", "status": "processing", "created_at", "size_bytes", "chunks_total", "chunks_embedded" }]`. Parsing/chunking runs in background.
- `GET /api/documents` — list documents with pagination (query: `project_id`, `limit` default 50, `offset` default 0). Returns `{ "items": [...], "total", "limit", "offset" }`; each item has `status`: `uploaded` | `processing` | `embedding` | `done` | `error`, and `chunks_total` / `chunks_embedded` for progress.
- `DELETE /api/documents/{id}` — delete document and its file (204).
- `POST /api/documents/{id}/reprocess` — re-run parsing/chunking (e.g. after fix).

**Phase 3 (Embedding & vector storage)**
- After chunks are created, a background task embeds them via OpenAI `text-embedding-3-small` (1536 dims) and stores vectors in `chunks.embedding`. Document status moves to `embedding` then `done`. If `OPENAI_API_KEY` is not set, zero vectors are stored so search code can be tested.
- Dashboard shows “Embedding: X/Y” while embedding is in progress.

**Phase 4 (Query engine & chat response)**
- `POST /api/query` and `POST /api/chat` — RAG query. Body: `{ "question": "How do I reset my password?", "project_id": "<uuid> (optional)" }`. Response: `{ "answer": "...", "sources": ["file1.pdf", ...] }`. The service embeds the question, retrieves top-K chunks by vector similarity, builds a prompt with context, calls GPT-4o, and returns the answer plus source filenames. Each request is logged to the `queries` table (question, answer, sources, response_time_ms). If there are no chunks or the API is unavailable, a configurable fallback answer is returned.

**Phase 5 (Chatbot widget integration)**
- **Widget script:** `GET /widget.js` — vanilla JS embeddable chat. Include on any site via `<script src="https://YOUR-BACKEND/widget.js" data-project-id="UUID" data-api-base="https://YOUR-BACKEND"></script>`. The widget loads config from `GET /api/widget/config?project_id=`, sends questions via `POST /api/query`, and shows answers with message history and scrolling.
- **Test Chat:** `GET /widget-preview?project_id=...` — minimal HTML that loads the widget (for dashboard “Test Chat” iframe).
- **Widget config (public):** `GET /api/widget/config?project_id=` — returns `{ bot_name, avatar_url, theme_color, welcome_message }` for the widget (CORS-friendly).
- **Widget config (dashboard):** `GET /api/projects/{id}/widget-config`, `PUT /api/projects/{id}/widget-config` — get/update bot name, avatar URL, theme color, welcome message (stored in `projects.widget_config` JSONB).
- **CORS:** For the widget to work on customer sites, set `CORS_ORIGINS` to your customer domains (comma-separated) or `*` (any origin; credentials then disabled). Defaults include localhost.

**Phase 6 (Frontend dashboard & analytics)**
- **Query analytics:** `GET /api/analytics/queries?start=&end=&project_id=` — returns `queries_by_day`, `top_questions` (top 5), `total_queries`, `avg_response_time_ms`. Dashboard shows charts (Recharts) and date range filter (7/30/90 days).
- **Performance:** `GET /api/analytics/performance?project_id=&days=` — returns `avg_response_time_ms`, `p95_response_time_ms`, `total_queries`, `period_start`, `period_end`. Dashboard shows avg/p95 response time and total queries.
- **Chatbot customization:** `GET /api/projects/{id}/chatbot-config`, `PUT /api/projects/{id}/chatbot-config` — get/update `greeting`, `fallback_answer`, `personality`, `language`. Stored in `projects.chatbot_config` JSONB. The query route uses these to override fallback and system prompt (personality/language).
- **Settings status:** `GET /api/settings/status` — returns `openai_configured`, `environment` (no secrets). Dashboard Settings page shows OpenAI key status and placeholders for profile/billing/team.

**Phase 7 (Testing, optimization & production-readiness)**
- **Vector optimization:** On startup, the backend creates an HNSW index on `chunks.embedding` (pgvector 0.5+) for fast nearest-neighbor search. If the extension is older, index creation is skipped and a warning is logged.
- **Token budgeting:** Context sent to GPT-4o is capped via `RAG_MAX_CONTEXT_CHARS` (default 12 000 chars ≈ 3k tokens) so the prompt stays within model limits. Configurable in `.env`.
- **Rate limiting:** `POST /api/query` and `POST /api/chat` are limited per IP (default 60 requests/minute). When exceeded, the API returns **429 Too Many Requests** with `Retry-After: 60`. Configure with `RATE_LIMIT_QUERIES_PER_MINUTE`.
- **Async background processing:** File parsing and embedding run in FastAPI `BackgroundTasks` so uploads return immediately; the frontend polls for status. For high volume, consider Celery/Redis.
- **Logging & observability:** Every request is logged (method, path, status, duration_ms). **Prometheus:** `GET /metrics` exposes `botgpt_http_requests_total`, `botgpt_http_request_duration_seconds`, and RAG-specific counters/histograms. Scrape this endpoint for Grafana or cloud monitoring.
- **Security:** Filenames are sanitized; input is validated; OpenAI API key is server-side only. Auth is out of scope but the design allows adding it later.

### Database (Neon)

The app is configured for **Neon** Postgres. Set `DATABASE_URL` in `.env` to your Neon connection string (pooled recommended). On first start the backend creates the pgvector extension and tables: `projects`, `documents`, `chunks`, `embeddings`, `queries`, `users`, and a default project. See [docs/NEON_SETUP.md](docs/NEON_SETUP.md) for details.

### Tests (Phase 2)

From project root (no DB required for parsing/chunking):

```bash
python -c "from server.chunking import chunk_text; from server.parsing import parse_txt, parse_csv; print('OK')"
# Or: pytest tests/ -v   (if pytest deps are compatible)
```

---

## Frontend

```bash
npm install
npm run dev:client   # Vite dev server (proxies /api to backend)
npm run dev          # Client + backend concurrently
npm run build        # Build client to dist/public
```

Dashboard **Knowledge Base** (File Upload) uses the real API: list documents, upload (with client-side type/size validation), delete, retry on error.

---

## Production checklist

- **Database:** Set `DATABASE_URL` to your Neon connection string (pooled); Neon has pgvector enabled by default.
- **CORS:** Set `CORS_ORIGINS` in `.env` to a comma-separated list of allowed origins (e.g. your dashboard and widget host). Defaults include localhost only.
- **Uploads:** Files are stored under `uploads/` (configurable via `UPLOADS_DIR`). Ensure the app has write access; consider moving to object storage (S3) for scale.
- **Request size:** Upload limit is 50MB per file and 20 files per request (configurable). Put a reverse proxy (e.g. nginx) in front with a matching or larger client body limit if needed.
- **Security:** Filenames are sanitized; path traversal in background task is guarded. Keep API keys and secrets in environment variables.
- **Health:** Use `GET /health` for liveness and `GET /api/health` for readiness (returns 503 if DB is down).
- **Rate limiting:** Tune `RATE_LIMIT_QUERIES_PER_MINUTE` if needed; 429 responses include `Retry-After`.
- **Monitoring:** Scrape `GET /metrics` (Prometheus format) for request counts, latencies, and RAG query metrics.
- **HNSW index:** Requires pgvector 0.5+; if unavailable, vector search still works without the index (slower on large tables).

## Development

- Backend: `npm run dev:server` or `uvicorn server.main:app --reload --port 5000`
- Client: `npm run dev:client` (port 5173, proxies `/api` to 5000)
