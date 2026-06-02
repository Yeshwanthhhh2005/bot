# Neon Database Setup for BotPlexus

BotPlexus uses **Neon** (serverless Postgres with pgvector) as the recommended database. This guide gets you from zero to a working connection.

## 1. Create a Neon project

1. Go to [https://neon.tech](https://neon.tech) and sign up (free tier is enough).
2. Create a new project (e.g. `botgpt`).
3. Choose a region close to you.
4. Neon creates a default branch (`main`) and a database (e.g. `neondb`). pgvector is **included** — no extra setup.

## 2. Get your connection string

1. In the [Neon Console](https://console.neon.tech), open your project.
2. Click **Connect** (or go to the connection details for your branch).
3. Select:
   - **Branch:** main (or your branch)
   - **Database:** neondb (or your DB name)
   - **Role:** your role (e.g. the project owner)
   - **Connection pooling:** **On** (recommended) — the hostname will contain `-pooler`.
4. Copy the **connection string**. It looks like:
   ```text
   postgresql://USER:PASSWORD@ep-xxxxx-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require
   ```

## 3. Configure BotPlexus

1. In the BotPlexus project root, open or create `.env`.
2. Set `DATABASE_URL` to the copied string (no quotes needed, one line):
   ```env
   DATABASE_URL=postgresql://youruser:yourpassword@ep-xxxxx-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require
   ```
3. Save the file and **restart the backend** (e.g. stop and run `npm run dev` again).

The backend will:

- Connect with **SSL** (required by Neon).
- Run `CREATE EXTENSION IF NOT EXISTS vector` and create all tables (projects, documents, chunks, queries, etc.) on first run.
- Create the default project and HNSW index on `chunks.embedding`.

## 4. Optional: pool size

Neon’s pooler handles many connections. The app uses a small connection pool (default `min_size=1`, `max_size=10`). You can tune in `.env`:

```env
DATABASE_POOL_MIN_SIZE=1
DATABASE_POOL_MAX_SIZE=10
```

## 5. Verify

- **Health:** `GET http://localhost:5000/api/health` — should return `"database": "connected"` when Neon is set correctly.
- **Projects:** `GET http://localhost:5000/api/projects` — should return at least the default project (no 503).

## Troubleshooting

| Issue | What to do |
|-------|------------|
| 503 on `/api/projects` or `/api/health` | Check `DATABASE_URL` in `.env`, restart backend. Ensure the string is from Neon **Connect** and includes `?sslmode=require`. |
| SSL/certificate errors | The app enables SSL automatically for URLs containing `neon.tech` or `sslmode=require`. Use the connection string as copied from Neon. |
| “Extension vector does not exist” | Neon supports pgvector by default. If you see this, confirm you’re connected to the Neon project (not an old/local DB). |
| Connection timeouts | Prefer the **pooled** connection string (host with `-pooler`). Check region vs your server location. |

## Schema and SQL (Neon-compatible)

All database usage in BotPlexus is written for **Neon** (and any Postgres with pgvector):

- **`server/schema.sql`** — Tables and indexes for Neon (projects, documents, chunks, queries, users, JSONB config). Uses standard Postgres: `UUID`, `TIMESTAMPTZ`, `JSONB`, `vector(1536)`, `DO $$ ... $$` for idempotent alters.
- **`server/database.py`** — Creates `vector` extension on connect; runs schema with correct handling of `DO $$` blocks; creates HNSW index on `chunks.embedding` (pgvector 0.5+).
- **Routes** — All queries use parameterized SQL (`$1`, `$2`, …), standard types, and features supported by Neon (e.g. `percentile_cont`, `date(created_at)`, `ANY($1::uuid[])`).

No changes are required to SQL for Neon; set `DATABASE_URL` and the app is ready.

## References

- [Neon: Connect from any application](https://neon.tech/docs/connect/connect-from-any-app)
- [Neon: Connection pooling](https://neon.tech/docs/connect/connection-pooling)
- [Neon: pgvector](https://neon.tech/docs/extensions/pgvector)
