# RLS Rollout — Engineer's Guide

BotPlexus now has **Row-Level Security** policies on every PII-bearing table
(migration `014_rls_pii_tables.py` extends the original schema policies to
`customers`, `customer_memory`, `audit_log`, `agentic_turns`,
`tool_egress_log`, `pending_turns`).

The policies use a **bypass-when-unset** clause, so legacy code paths that
still call `pool.acquire()` are unaffected. RLS engages only when a query
runs on a connection that has set `app.current_project_id`.

This document is the rollout playbook for converting every tenant-scoped
route off `pool.acquire()` onto `acquire_for_project(project_id)`. Once
every route migrates, a follow-up migration will drop the bypass clause and
RLS becomes a true defense-in-depth backstop.

## The pattern

### Before

```python
from server.database import get_pool

async def list_documents(project_id: UUID, ...):
    pool = await get_pool()
    await check_project_permission(pool, current_user.user_id, project_id, "read")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM documents WHERE project_id = $1", project_id,
        )
    return rows
```

### After

```python
from server.database import get_pool
from server.tenant_db import acquire_for_project

async def list_documents(project_id: UUID, ...):
    pool = await get_pool()
    # check_project_permission still needs the raw pool — it queries
    # `team_members` and `projects` cross-tenant.
    await check_project_permission(pool, current_user.user_id, project_id, "read")
    async with acquire_for_project(project_id) as conn:
        rows = await conn.fetch(
            "SELECT * FROM documents WHERE project_id = $1", project_id,
        )
    return rows
```

The explicit `WHERE project_id = $1` clause stays — RLS is *defence in depth*,
not a replacement for app-layer filtering. With both in place, a bug in
either layer is caught by the other.

## When to keep using `pool.acquire()`

- **Background workers** (retention worker, sync worker, recovery worker)
  — they operate across all projects.
- **Auth / billing / team-management endpoints** that consult the `users`,
  `team_members`, `subscriptions`, `audit_log` tables across tenants.
- **Cross-project admin endpoints** — none exist today; if you add one,
  use `pool.acquire()` and document why.

## Already migrated

| Route file | Status |
|------------|--------|
| `server/routes/customers.py` | ✅ Full (list, detail, export, erasure, memory delete) |

## Migration queue (in priority order)

Convert routes in this order — front-load the ones that touch the most PII
or are easiest to verify.

1. **`server/routes/documents.py`** — `list_documents`, `delete_document`,
   `upload_documents` (writes — verify the INSERT WITH CHECK clause).
2. **`server/routes/conversations.py`** — chat history reads.
3. **`server/routes/leads.py`** — customer-submitted leads contain PII.
4. **`server/routes/contacts.py`** — same.
5. **`server/routes/tool_executions.py`** — admin reads of agent activity.
6. **`server/routes/egress_log.py`** — compliance dashboard.
7. **`server/routes/evals.py`** — eval cases may contain customer queries.
8. **`server/routes/api_keys.py`** — bound to a project; keep `pool.acquire()`
   only for the `users` join.
9. **`server/routes/projects.py`** — partial; the `projects` table is
   ownership-scoped (not tenant-scoped) so most ops stay on the raw pool.
10. **`server/routes/teams.py`** — cross-tenant; stays on raw pool.

## Verifying a converted route

1. **Unit test:** assert the query returns rows for the in-scope project
   and *no* rows for a different project, even when the `WHERE` clause is
   deliberately removed in the test.
2. **Smoke test:** run `python -m server.tenant_db` (or `verify_pool_is_rls_ready()`)
   to confirm the pool can set the session variable.
3. **Logs:** the converted route should emit no `current_setting` errors
   during normal use.

## Removing the bypass clause (final phase)

Once every route in the migration queue is converted:

1. Audit `grep -r "pool.acquire" server/routes/` — only the cross-tenant
   exceptions documented above should remain.
2. Ship a migration that rewrites every RLS policy to remove the
   `OR current_setting(...) IS NULL` half of the predicate.
3. Run the full test suite. Any route that still uses `pool.acquire()` on a
   tenant-scoped table will fail loudly (no rows returned).
4. Fix the holdouts. Ship.

After that, BotPlexus has true database-layer tenant isolation. A bug in any
single route cannot cross-leak — Postgres refuses.

## Performance note

`acquire_for_project` issues one extra `SET LOCAL` per checkout. On Neon
(pool-mode connections) this is < 1ms. We have not observed any latency
regression in benchmarks.
