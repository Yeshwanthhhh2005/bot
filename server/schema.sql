-- BotGPT schema for Neon (neondb) / Postgres with pgvector
-- Compatible with Neon serverless Postgres. Extension vector is created in database.py on first connect.
-- Run automatically on app startup; idempotent (IF NOT EXISTS, ON CONFLICT DO NOTHING).

-- Projects: tenant/workspace scope for documents and chatbot config
CREATE TABLE IF NOT EXISTS projects (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name       TEXT NOT NULL DEFAULT 'Default Project',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Documents: uploaded files (PDF, DOCX, CSV, etc.)
CREATE TABLE IF NOT EXISTS documents (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    filename   TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'uploaded' CHECK (status IN ('uploaded', 'processing', 'done', 'error')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_documents_project_id ON documents(project_id);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);

-- Phase 2: stored filename on disk (under uploads/<id>/)
DO $$ BEGIN
    ALTER TABLE documents ADD COLUMN stored_filename TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Error granularity: optional message when status is 'error' (e.g. parse failed vs embedding failed)
DO $$ BEGIN
    ALTER TABLE documents ADD COLUMN error_message TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Chunks: text segments from parsed documents (Phase 3: embedding vector for semantic search)
CREATE TABLE IF NOT EXISTS chunks (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    chunk_index INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks(document_id);

-- Phase 3: add embedding column (1536 = text-embedding-3-small)
DO $$ BEGIN
    ALTER TABLE chunks ADD COLUMN embedding vector(1536);
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 6: add full-text search column and GIN index for hybrid search
DO $$ BEGIN
    ALTER TABLE chunks ADD COLUMN tsv tsvector
        GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;
EXCEPTION WHEN duplicate_column THEN NULL;
       WHEN feature_not_supported THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON chunks USING gin(tsv);

-- Phase 3: allow document status 'embedding' (parsing done, embedding in progress)
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_status_check
    CHECK (status IN ('uploaded', 'processing', 'embedding', 'done', 'error'));

-- Legacy: embeddings table is unused; vector storage is in chunks.embedding.
-- Kept for backward compatibility; can be dropped in a future migration.
CREATE TABLE IF NOT EXISTS embeddings (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chunk_id    UUID NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_embeddings_chunk_id ON embeddings(chunk_id);
COMMENT ON TABLE embeddings IS 'Legacy unused - vectors stored in chunks.embedding';

-- Queries: log of user questions and answers for analytics
CREATE TABLE IF NOT EXISTS queries (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       UUID REFERENCES projects(id) ON DELETE SET NULL,
    question         TEXT NOT NULL,
    answer           TEXT,
    sources         JSONB,
    response_time_ms INT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_queries_project_id ON queries(project_id);
CREATE INDEX IF NOT EXISTS idx_queries_created_at ON queries(created_at);

-- Users: optional for future auth (Phase 1 placeholder)
CREATE TABLE IF NOT EXISTS users (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username   TEXT NOT NULL UNIQUE,
    password   TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Phase 5: widget customization (branding, colors, welcome message) per project
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN widget_config JSONB DEFAULT '{}';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 6: chatbot behavior (greeting, fallback, personality, language) per project
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN chatbot_config JSONB DEFAULT '{}';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 8: Auth - add email column to users for login identity
DO $$ BEGIN
    ALTER TABLE users ADD COLUMN email TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
-- Backfill email from username for any existing rows
UPDATE users SET email = username WHERE email IS NULL;
-- Make email NOT NULL once backfilled
DO $$ BEGIN
    ALTER TABLE users ALTER COLUMN email SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email);

-- Phase 8: Multi-tenancy - bind projects to users (nullable: default project has user_id = NULL)
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN user_id UUID REFERENCES users(id) ON DELETE CASCADE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
CREATE INDEX IF NOT EXISTS idx_projects_user_id ON projects(user_id);
-- Composite index speeds up ownership checks: WHERE id = $1 AND user_id = $2
CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_id_user_id ON projects(id, user_id);

-- Supabase auth: make username/password optional (Supabase manages credentials)
DO $$ BEGIN
    ALTER TABLE users ALTER COLUMN password DROP NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$ BEGIN
    ALTER TABLE users ALTER COLUMN username DROP NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$ BEGIN
    ALTER TABLE users DROP CONSTRAINT users_username_key;
EXCEPTION WHEN others THEN NULL;
END $$;

-- Default project for Neon / single-tenant MVP (required by app and widget)
INSERT INTO projects (id, name)
VALUES ('00000000-0000-0000-0000-000000000001'::UUID, 'Default Project')
ON CONFLICT (id) DO NOTHING;

-- Phase B: Conversation history — chat sessions and per-message storage
CREATE TABLE IF NOT EXISTS chat_sessions (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
    source     TEXT NOT NULL DEFAULT 'widget',
    metadata   JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_chat_sessions_project_id ON chat_sessions(project_id);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_created_at ON chat_sessions(created_at);

CREATE TABLE IF NOT EXISTS messages (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id       UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content          TEXT NOT NULL,
    sources          JSONB DEFAULT '[]',
    satisfaction     SMALLINT,
    response_time_ms INT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages(created_at);

-- Phase B: Add session_id to queries for linking analytics to conversations
DO $$ BEGIN
    ALTER TABLE queries ADD COLUMN session_id UUID REFERENCES chat_sessions(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase C: Billing — plans, subscriptions, usage tracking
CREATE TABLE IF NOT EXISTS plans (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    query_limit      INT NOT NULL DEFAULT 500,
    document_limit   INT NOT NULL DEFAULT 5,
    project_limit    INT NOT NULL DEFAULT 1,
    price_cents      INT NOT NULL DEFAULT 0,
    stripe_price_id  TEXT,
    active           BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO plans (id, name, query_limit, document_limit, project_limit, price_cents) VALUES
    ('free',       'Free',       500,   5,   1,     0),
    ('pro',        'Pro',        5000,  50,  5,  1900),
    ('enterprise', 'Enterprise', 50000, 500, 20, 9900)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS subscriptions (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_id                TEXT NOT NULL REFERENCES plans(id),
    stripe_subscription_id TEXT,
    stripe_customer_id     TEXT,
    status                 TEXT NOT NULL DEFAULT 'active',
    current_period_start   TIMESTAMPTZ,
    current_period_end     TIMESTAMPTZ,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_subscriptions_user_id ON subscriptions(user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_stripe_subscription_id ON subscriptions(stripe_subscription_id);

CREATE TABLE IF NOT EXISTS usage_tracking (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    month          TEXT NOT NULL,
    query_count    INT NOT NULL DEFAULT 0,
    document_count INT NOT NULL DEFAULT 0,
    UNIQUE(user_id, month)
);

-- Phase D: API keys for programmatic access
CREATE TABLE IF NOT EXISTS api_keys (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
    key_hash   TEXT NOT NULL UNIQUE,
    key_prefix TEXT NOT NULL,
    name       TEXT NOT NULL DEFAULT 'My API Key',
    last_used  TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys(user_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash ON api_keys(key_hash);

-- Phase E: max_similarity tracking on queries
DO $$ BEGIN
    ALTER TABLE queries ADD COLUMN max_similarity FLOAT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 1 Security: embedded_chunks counter for resumable embedding
DO $$ BEGIN
    ALTER TABLE documents ADD COLUMN embedded_chunks INT NOT NULL DEFAULT 0;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 1 Security: reprocess_count to enforce max retry limit
DO $$ BEGIN
    ALTER TABLE documents ADD COLUMN reprocess_count INT NOT NULL DEFAULT 0;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase 1 Security: add 'failed' status (permanent failure after max retries)
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_status_check
    CHECK (status IN ('uploaded', 'processing', 'embedding', 'done', 'error', 'failed'));

-- Phase 4: conversation handoff requests (low-confidence escalation to human)
CREATE TABLE IF NOT EXISTS handoff_requests (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID REFERENCES projects(id) ON DELETE CASCADE,
    session_id   UUID REFERENCES chat_sessions(id) ON DELETE SET NULL,
    user_email   TEXT,
    user_message TEXT,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'resolved', 'dismissed')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_handoff_requests_project_id ON handoff_requests(project_id);
CREATE INDEX IF NOT EXISTS idx_handoff_requests_status     ON handoff_requests(status);

-- Phase 5: Onboarding tracking — marks when a user has completed the first-time wizard
DO $$ BEGIN
    ALTER TABLE users ADD COLUMN onboarding_completed BOOLEAN NOT NULL DEFAULT FALSE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
