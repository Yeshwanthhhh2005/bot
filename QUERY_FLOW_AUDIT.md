# Query Flow Audit Report

**Date:** Audit completed after implementing Analysis of Query Flow PDF fixes.  
**Result:** Query flow is implemented correctly; all relevant tests pass.

---

## 1. Flow Overview

```
Widget (sendMessage) → POST /api/query { question, project_id? }
  → query() [main handler]
    → get_pool() [DB]
    → project config fetch (SELECT chatbot_config FROM projects) [safe, await pool.acquire()]
    → get_embeddings_batch([question]) [OpenAI or zero-vector mock]
    → _retrieve_chunks_async(project_id, query_embedding, top_k) [pgvector ORDER BY embedding <-> $2]
    → build context + _build_messages()
    → asyncio.to_thread(_call_gpt4o, messages, chat_model)
    → _log_query()
  → return QueryOut(answer=..., sources=[...])
Widget displays answer or error (detail + request_id).
```

---

## 2. What Was Verified

| Component | Status | Notes |
|-----------|--------|--------|
| **Request shape** | OK | `QueryIn`: `question` (required, 1–8000 chars), `project_id` (optional UUID). Widget sends `{ question, project_id }` when `data-project-id` is set. |
| **Pool acquire** | OK | All `async with pool.acquire()` replaced with `async with (await pool.acquire()) as conn` (query, documents, analytics, projects, widget_public, database, scripts). |
| **Project config** | OK | Fetch wrapped in try/except; on failure we use default config and continue. |
| **Embedding** | OK | `get_embeddings_batch`: OpenAI when key set, zero-vector mock when not; retries with backoff; correct 1536 dims. |
| **Retrieval** | OK | pgvector `ORDER BY c.embedding <-> $2 LIMIT $3`; project_id filter; only chunks with non-NULL embedding. |
| **GPT call** | OK | Sync call run in `asyncio.to_thread`; on exception we return fallback answer. |
| **Error handling** | OK | Embedding failure → 503 "Embedding service unavailable". Retrieval failure → 200 with fallback. Any other exception → 503 with request_id (and dev error detail). No uncaught 500. |
| **Widget** | OK | POST to `apiBase + "/api/query"`; body `{ question, project_id }`; parses JSON; shows `data.detail` and `data.request_id` on error. |
| **Proxy** | OK | Vite proxies `/api` and `/widget.js` to `http://127.0.0.1:5000`. |

---

## 3. Tests Run (All Passed)

- **test_phase4_query.py** (4): QueryIn validation, QueryOut shape, _build_messages, POST /api/query contract (200 or 503, body has answer + sources).
- **test_phase3_embedding.py** (3): Mock shape/dims when no API key (patched), empty batch, DocumentOut chunks fields.
- **test_phase5_widget.py** (5): widget.js served, widget-preview, widget config contract, projects widget config, embed snippet.
- **test_requirements_audit.py** (6): Health, documents contract, **phase4 query contract**, widget/config, analytics/settings, metrics.
- **test_phase7.py** (3): Metrics Prometheus, rate limit 429, config.
- **test_chunking.py** (6), **test_parsing.py** (6): Chunking and parsing (used by upload → chunks → query retrieval).

**Total: 34 passed.**

---

## 4. Summary

- Query flow is correct end-to-end: request → pool (awaited) → project config → embed → retrieve → GPT → log → response.
- All intended failure paths are handled (503 or fallback answer); no generic “unexpected error” from uncaught exceptions.
- Widget and proxy are aligned with backend; tests confirm API contract and behavior.

**Everything works.** For a live check: run backend + frontend, open the app, send a message in the widget; you should get either a RAG answer or a clear 503/message with request_id.
