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
