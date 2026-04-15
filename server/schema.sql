-- =======================================================================
-- BotGPT Database Schema
-- This file is the source of truth for the initial schema.
-- For incremental changes, create an Alembic migration instead:
--   alembic revision -m "description"
-- See alembic/versions/ for migration history.
-- =======================================================================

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

-- Legacy seed data — silently ignored when the new 7-tier schema is already in place.
DO $$ BEGIN
    INSERT INTO plans (id, name, query_limit, document_limit, project_limit, price_cents) VALUES
        ('free',       'Free',       500,   5,   1,     0),
        ('pro',        'Pro',        5000,  50,  5,  1900),
        ('enterprise', 'Enterprise', 50000, 500, 20, 9900)
    ON CONFLICT (id) DO NOTHING;
EXCEPTION WHEN OTHERS THEN NULL;
END $$;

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

-- Phase Billing: Expanded 7-tier plans with feature flags
-- Drop old plans table and recreate with expanded columns
DROP TABLE IF EXISTS plans CASCADE;
CREATE TABLE plans (
    id                    TEXT PRIMARY KEY,
    name                  TEXT NOT NULL,
    query_limit           INT NOT NULL DEFAULT 100,
    document_limit        INT NOT NULL DEFAULT 3,
    project_limit         INT NOT NULL DEFAULT 1,
    max_file_size_mb      INT NOT NULL DEFAULT 5,
    max_api_keys          INT NOT NULL DEFAULT 0,
    max_scrape_pages      INT NOT NULL DEFAULT 0,
    rate_limit_per_min    INT NOT NULL DEFAULT 5,
    allow_streaming       BOOLEAN NOT NULL DEFAULT FALSE,
    allow_handoff         BOOLEAN NOT NULL DEFAULT FALSE,
    allow_export          BOOLEAN NOT NULL DEFAULT FALSE,
    allow_remove_branding BOOLEAN NOT NULL DEFAULT FALSE,
    allow_custom_css      BOOLEAN NOT NULL DEFAULT FALSE,
    allow_url_scraping    BOOLEAN NOT NULL DEFAULT FALSE,
    analytics_level       TEXT NOT NULL DEFAULT 'basic'
                          CHECK (analytics_level IN ('basic', 'full', 'full_export', 'custom')),
    themes_available      TEXT NOT NULL DEFAULT 'limited'
                          CHECK (themes_available IN ('limited', 'all', 'all_custom')),
    support_level         TEXT NOT NULL DEFAULT 'none'
                          CHECK (support_level IN ('none', 'email', 'priority_email', 'slack', 'dedicated', 'dedicated_sla')),
    price_usd_cents       INT NOT NULL DEFAULT 0,
    price_inr_paise       INT NOT NULL DEFAULT 0,
    stripe_price_id_usd   TEXT,
    stripe_price_id_inr   TEXT,
    active                BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order            INT NOT NULL DEFAULT 0
);

INSERT INTO plans (id, name, query_limit, document_limit, project_limit, max_file_size_mb, max_api_keys, max_scrape_pages, rate_limit_per_min, allow_streaming, allow_handoff, allow_export, allow_remove_branding, allow_custom_css, allow_url_scraping, analytics_level, themes_available, support_level, price_usd_cents, price_inr_paise, sort_order) VALUES
('free',       'Free',       100,       3,      1,   5,    0,    0,     5,   FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, 'basic',       'limited',    'none',           0,         0,       0),
('starter',    'Starter',    1000,      10,     2,   15,   1,    0,     10,  TRUE,  FALSE, FALSE, FALSE, FALSE, FALSE, 'basic',       'all',        'email',          1200,      49900,   1),
('growth',     'Growth',     5000,      30,     5,   30,   3,    10,    20,  TRUE,  TRUE,  FALSE, FALSE, FALSE, TRUE,  'full',        'all',        'email',          2900,      149900,  2),
('pro',        'Pro',        25000,     100,    15,  50,   10,   50,    40,  TRUE,  TRUE,  TRUE,  TRUE,  FALSE, TRUE,  'full_export', 'all',        'priority_email', 5900,      299900,  3),
('business',   'Business',   100000,    500,    50,  100,  50,   200,   80,  TRUE,  TRUE,  TRUE,  TRUE,  FALSE, TRUE,  'full_export', 'all',        'slack',          11900,     599900,  4),
('scale',      'Scale',      500000,    2000,   150, 200,  9999, 1000,  150, TRUE,  TRUE,  TRUE,  TRUE,  FALSE, TRUE,  'full_export', 'all',        'dedicated',      24900,     1299900, 5),
('enterprise', 'Enterprise', 999999999, 999999, 9999,500,  9999, 99999, 300, TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  'custom',      'all_custom', 'dedicated_sla',  49900,     2499900, 6)
ON CONFLICT (id) DO UPDATE SET
    name=EXCLUDED.name, query_limit=EXCLUDED.query_limit, document_limit=EXCLUDED.document_limit,
    project_limit=EXCLUDED.project_limit, max_file_size_mb=EXCLUDED.max_file_size_mb,
    max_api_keys=EXCLUDED.max_api_keys, max_scrape_pages=EXCLUDED.max_scrape_pages,
    rate_limit_per_min=EXCLUDED.rate_limit_per_min,
    allow_streaming=EXCLUDED.allow_streaming, allow_handoff=EXCLUDED.allow_handoff,
    allow_export=EXCLUDED.allow_export, allow_remove_branding=EXCLUDED.allow_remove_branding,
    allow_custom_css=EXCLUDED.allow_custom_css, allow_url_scraping=EXCLUDED.allow_url_scraping,
    analytics_level=EXCLUDED.analytics_level, themes_available=EXCLUDED.themes_available,
    support_level=EXCLUDED.support_level, price_usd_cents=EXCLUDED.price_usd_cents,
    price_inr_paise=EXCLUDED.price_inr_paise, sort_order=EXCLUDED.sort_order;

-- Recreate subscriptions FK to new plans table
DO $$ BEGIN
    ALTER TABLE subscriptions DROP CONSTRAINT IF EXISTS subscriptions_plan_id_fkey;
    ALTER TABLE subscriptions ADD CONSTRAINT subscriptions_plan_id_fkey
        FOREIGN KEY (plan_id) REFERENCES plans(id);
EXCEPTION WHEN others THEN NULL;
END $$;

-- Add currency and region columns to subscriptions
DO $$ BEGIN
    ALTER TABLE subscriptions ADD COLUMN currency TEXT NOT NULL DEFAULT 'usd';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

DO $$ BEGIN
    ALTER TABLE subscriptions ADD COLUMN region TEXT NOT NULL DEFAULT 'global';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Auto-sync columns for URL-scraped documents
DO $$ BEGIN ALTER TABLE documents ADD COLUMN source_url TEXT; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE documents ADD COLUMN sync_interval_hours INT; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE documents ADD COLUMN last_synced_at TIMESTAMPTZ; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE documents ADD COLUMN next_sync_at TIMESTAMPTZ; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE documents ADD COLUMN sync_status TEXT DEFAULT 'none' CHECK (sync_status IN ('none','scheduled','syncing','synced','failed')); EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE documents ADD COLUMN content_hash TEXT; EXCEPTION WHEN duplicate_column THEN NULL; END $$;

CREATE INDEX IF NOT EXISTS idx_documents_next_sync ON documents(next_sync_at)
    WHERE sync_interval_hours IS NOT NULL AND next_sync_at IS NOT NULL;

-- Feature 1: Webhook Actions — HTTP triggers fired on conversation events
CREATE TABLE IF NOT EXISTS webhook_actions (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name             TEXT NOT NULL,
    description      TEXT,
    trigger_type     TEXT NOT NULL CHECK (trigger_type IN (
                         'on_handoff', 'on_low_confidence', 'on_keyword',
                         'on_new_conversation', 'on_conversation_end', 'on_negative_feedback'
                     )),
    trigger_config   JSONB NOT NULL DEFAULT '{}',
    webhook_url      TEXT NOT NULL,
    webhook_method   TEXT NOT NULL DEFAULT 'POST' CHECK (webhook_method IN ('POST', 'PUT')),
    webhook_headers  JSONB NOT NULL DEFAULT '{}',
    active           BOOLEAN NOT NULL DEFAULT TRUE,
    last_triggered_at TIMESTAMPTZ,
    trigger_count    INT NOT NULL DEFAULT 0,
    last_error       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_webhook_actions_project ON webhook_actions(project_id);
CREATE INDEX IF NOT EXISTS idx_webhook_actions_trigger ON webhook_actions(project_id, trigger_type) WHERE active = TRUE;

-- Webhook delivery log — one row per send attempt, supports retry with backoff
CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    webhook_action_id UUID NOT NULL REFERENCES webhook_actions(id) ON DELETE CASCADE,
    payload           JSONB NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'delivered', 'failed')),
    attempts          INT NOT NULL DEFAULT 0,
    next_retry_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error        TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Worker poll: fetch due pending deliveries efficiently
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_pending
    ON webhook_deliveries(next_retry_at)
    WHERE status = 'pending';

-- Logs endpoint: fetch deliveries for a given webhook action
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_action
    ON webhook_deliveries(webhook_action_id, created_at DESC);

-- Feature 2: Leads — contact information captured via AI function calling
CREATE TABLE IF NOT EXISTS leads (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
    session_id UUID REFERENCES chat_sessions(id) ON DELETE SET NULL,
    name       TEXT,
    email      TEXT,
    phone      TEXT,
    company    TEXT,
    intent     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_leads_project_id ON leads(project_id);
CREATE INDEX IF NOT EXISTS idx_leads_created_at ON leads(created_at);
CREATE INDEX IF NOT EXISTS idx_leads_email      ON leads(email);

-- Phase 4: Channel connections — OAuth tokens and config per channel per project
CREATE TABLE IF NOT EXISTS channel_connections (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    channel    TEXT NOT NULL CHECK (channel IN ('slack', 'whatsapp', 'discord', 'telegram', 'email')),
    -- Slack: { "workspace_id": "T123", "workspace_name": "Acme", "bot_token": "xoxb-...",
    --          "channel_ids": ["C123"], "bot_user_id": "U123" }
    config     JSONB NOT NULL DEFAULT '{}',
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'disconnected', 'error')),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(project_id, channel)
);

CREATE INDEX IF NOT EXISTS idx_channel_connections_project ON channel_connections(project_id);

-- Phase 4: Map channel-specific conversation IDs to BotGPT sessions
CREATE TABLE IF NOT EXISTS channel_session_map (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id               UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    channel                  TEXT NOT NULL,
    channel_conversation_id  TEXT NOT NULL,  -- e.g. Slack channel_id:thread_ts
    session_id               UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    channel_user_id          TEXT,
    created_at               TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(project_id, channel, channel_conversation_id)
);

CREATE INDEX IF NOT EXISTS idx_channel_session_map_lookup
    ON channel_session_map(project_id, channel, channel_conversation_id);

-- Phase 5: RBAC — team members per project
CREATE TABLE IF NOT EXISTS team_members (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id      UUID REFERENCES users(id) ON DELETE CASCADE,
    email        TEXT NOT NULL,
    role         TEXT NOT NULL DEFAULT 'viewer'
                 CHECK (role IN ('owner', 'admin', 'editor', 'viewer')),
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'active', 'revoked')),
    invited_by   UUID REFERENCES users(id),
    invite_token TEXT UNIQUE,
    accepted_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_team_members_project ON team_members(project_id);
CREATE INDEX IF NOT EXISTS idx_team_members_user    ON team_members(user_id);
CREATE INDEX IF NOT EXISTS idx_team_members_email   ON team_members(email);
CREATE UNIQUE INDEX IF NOT EXISTS idx_team_members_unique
    ON team_members(project_id, email) WHERE status != 'revoked';

-- Phase 5: Audit log — immutable event trail
CREATE TABLE IF NOT EXISTS audit_log (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       UUID REFERENCES users(id),
    project_id    UUID REFERENCES projects(id) ON DELETE CASCADE,
    action        TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id   TEXT,
    details       JSONB DEFAULT '{}',
    ip_address    TEXT,
    user_agent    TEXT,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_log_project ON audit_log(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_log_user    ON audit_log(user_id,    created_at DESC);

-- Phase 6: Cross-channel contact identity
CREATE TABLE IF NOT EXISTS contacts (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    email            TEXT,
    phone            TEXT,
    name             TEXT,
    tags             TEXT[] NOT NULL DEFAULT '{}',
    metadata         JSONB NOT NULL DEFAULT '{}',
    first_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_contacts_project     ON contacts(project_id);
CREATE INDEX IF NOT EXISTS idx_contacts_email       ON contacts(project_id, email) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_contacts_phone       ON contacts(project_id, phone) WHERE phone IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_contacts_last_seen   ON contacts(project_id, last_seen_at DESC);

-- Phase 6: link sessions to resolved contacts
DO $$ BEGIN
    ALTER TABLE chat_sessions ADD COLUMN contact_id UUID REFERENCES contacts(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

DO $$ BEGIN
    ALTER TABLE channel_session_map ADD COLUMN contact_id UUID REFERENCES contacts(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_chat_sessions_contact ON chat_sessions(contact_id) WHERE contact_id IS NOT NULL;

-- Phase 7: User-defined custom actions (bot can call any API the user configures)
CREATE TABLE IF NOT EXISTS custom_actions (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id           UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name                 TEXT NOT NULL,
    description          TEXT NOT NULL,
    parameters_schema    JSONB NOT NULL DEFAULT '{"type": "object", "properties": {}}',
    action_type          TEXT NOT NULL DEFAULT 'webhook'
                         CHECK (action_type IN ('webhook', 'integration')),
    -- Webhook config
    webhook_url          TEXT,
    webhook_method       TEXT DEFAULT 'POST',
    webhook_headers      JSONB DEFAULT '{}',
    webhook_body_template TEXT,
    -- Integration config
    integration_id       TEXT,
    integration_action   TEXT,
    integration_config   JSONB DEFAULT '{}',
    -- Settings
    active               BOOLEAN NOT NULL DEFAULT TRUE,
    require_confirmation BOOLEAN NOT NULL DEFAULT FALSE,
    success_message      TEXT,
    error_message        TEXT,
    execution_count      INT NOT NULL DEFAULT 0,
    last_executed_at     TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_custom_actions_project
    ON custom_actions(project_id) WHERE active = TRUE;

-- Phase 8: Environment separation (development / staging / production)
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN environment TEXT NOT NULL DEFAULT 'production'
        CHECK (environment IN ('development', 'staging', 'production'));
EXCEPTION WHEN duplicate_column THEN NULL;
         WHEN check_violation   THEN NULL;
END $$;

DO $$ BEGIN
    ALTER TABLE api_keys ADD COLUMN environment TEXT NOT NULL DEFAULT 'production'
        CHECK (environment IN ('development', 'staging', 'production'));
EXCEPTION WHEN duplicate_column THEN NULL;
         WHEN check_violation   THEN NULL;
END $$;

-- Phase 8: Self-improving knowledge suggestions
CREATE TABLE IF NOT EXISTS knowledge_suggestions (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id           UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    topic                TEXT NOT NULL,
    sample_questions     TEXT[] NOT NULL DEFAULT '{}',
    question_count       INT NOT NULL DEFAULT 0,
    suggested_title      TEXT NOT NULL,
    suggested_content    TEXT NOT NULL,
    status               TEXT NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'approved', 'rejected', 'published')),
    published_document_id UUID REFERENCES documents(id),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at          TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_knowledge_suggestions_project
    ON knowledge_suggestions(project_id, status);

-- ─────────────────────────────────────────────────────────────────────────────
-- Row-Level Security (RLS) — defense-in-depth for multi-tenant data isolation
--
-- Design:
--   • Application routes call set_config('app.current_project_id', '<uuid>', false)
--     via the project_context_conn() helper in server/database.py before querying.
--   • Each policy allows access when the setting is NULL/empty (background workers,
--     internal tasks) OR when project_id matches the set value (normal routes).
--   • FORCE ROW LEVEL SECURITY ensures policies apply even to the table owner role
--     used by the application connection.
--   • CREATE POLICY has no IF NOT EXISTS; wrapped in DO...EXCEPTION to be idempotent.
-- ─────────────────────────────────────────────────────────────────────────────

-- Helper macro for the bypass condition (avoids repetition in each policy).
-- Policy allows a row when:
--   (a) no project context is set on this connection  →  background worker / admin
--   (b) project_id matches the context               →  normal tenant request

-- ── documents ─────────────────────────────────────────────────────────────────
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_documents_project_isolation ON documents
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── chunks  (no direct project_id — scoped via document_id → documents) ───────
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_chunks_project_isolation ON chunks
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR document_id IN (
                SELECT id FROM documents
                WHERE project_id::text = current_setting('app.current_project_id', true)
            )
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR document_id IN (
                SELECT id FROM documents
                WHERE project_id::text = current_setting('app.current_project_id', true)
            )
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── queries ───────────────────────────────────────────────────────────────────
ALTER TABLE queries ENABLE ROW LEVEL SECURITY;
ALTER TABLE queries FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_queries_project_isolation ON queries
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── chat_sessions ─────────────────────────────────────────────────────────────
ALTER TABLE chat_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_sessions FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_chat_sessions_project_isolation ON chat_sessions
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── messages  (no direct project_id — scoped via session_id → chat_sessions) ──
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_messages_project_isolation ON messages
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR session_id IN (
                SELECT id FROM chat_sessions
                WHERE project_id::text = current_setting('app.current_project_id', true)
            )
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR session_id IN (
                SELECT id FROM chat_sessions
                WHERE project_id::text = current_setting('app.current_project_id', true)
            )
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── webhook_actions ───────────────────────────────────────────────────────────
ALTER TABLE webhook_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_actions FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_webhook_actions_project_isolation ON webhook_actions
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── webhook_deliveries ───────────────────────────────────────────────────────
-- No direct project_id column; join through webhook_actions for project isolation.
ALTER TABLE webhook_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_deliveries FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_webhook_deliveries_project_isolation ON webhook_deliveries
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR (
                SELECT project_id FROM webhook_actions wa WHERE wa.id = webhook_action_id
            )::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR (
                SELECT project_id FROM webhook_actions wa WHERE wa.id = webhook_action_id
            )::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── leads ─────────────────────────────────────────────────────────────────────
ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE leads FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_leads_project_isolation ON leads
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── contacts ──────────────────────────────────────────────────────────────────
ALTER TABLE contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE contacts FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_contacts_project_isolation ON contacts
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- ── custom_actions ────────────────────────────────────────────────────────────
ALTER TABLE custom_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE custom_actions FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_custom_actions_project_isolation ON custom_actions
        USING (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        )
        WITH CHECK (
            current_setting('app.current_project_id', true) IS NULL
            OR current_setting('app.current_project_id', true) = ''
            OR project_id::text = current_setting('app.current_project_id', true)
        );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;
