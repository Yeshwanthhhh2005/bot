-- =======================================================================
-- BotPlexus Database Schema
-- This file is the source of truth for the initial schema.
-- For incremental changes, create an Alembic migration instead:
--   alembic revision -m "description"
-- See alembic/versions/ for migration history.
-- =======================================================================

-- BotPlexus schema for Neon (neondb) / Postgres with pgvector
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
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id        UUID REFERENCES projects(id) ON DELETE SET NULL,
    question          TEXT NOT NULL,
    answer            TEXT,
    sources           JSONB,
    response_time_ms  INT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Migration 022: per-turn token + cost telemetry on the RAG path.
    -- See server/migrations/versions/022_add_token_usage_to_queries.py
    prompt_tokens     INT,
    completion_tokens INT,
    cached_tokens     INT,
    model             TEXT,
    tier              TEXT,
    cost_usd          NUMERIC(12, 8)
);

CREATE INDEX IF NOT EXISTS idx_queries_project_id ON queries(project_id);
CREATE INDEX IF NOT EXISTS idx_queries_created_at ON queries(created_at);
CREATE INDEX IF NOT EXISTS idx_queries_project_tier_created
    ON queries(project_id, tier, created_at DESC);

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

-- Voice agent: per-project voice settings (enabled, provider, voice, model,
-- language, speaking rate, phone …). Managed from the dashboard Voice Agent
-- page; read by the widget + the /api/widget/tts endpoint.
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN voice_config JSONB NOT NULL DEFAULT '{}'::jsonb;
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
-- email is intentionally NOT unique. One person may hold several Supabase
-- identities that all carry the same address but have distinct Supabase user
-- ids (email/password signup + "Continue with Google" + "Continue with GitHub").
-- We key every user on their Supabase id (the PK), never on email, so a plain
-- lookup index is all that's needed. A UNIQUE(email) index instead makes the
-- second such sign-in 500 in /api/auth/me with a duplicate-key violation.
-- Drop any pre-existing UNIQUE version of this index (from older schemas), then
-- (re)create it non-unique. Idempotent: a no-op once it's already non-unique.
DO $$ BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        WHERE c.relname = 'idx_users_email' AND i.indisunique
    ) THEN
        DROP INDEX idx_users_email;
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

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

-- (Removed) The single-tenant MVP seeded a default project with id 0000…0001
-- and user_id=NULL. Widget endpoints reject projects with NULL user_id, so the
-- seed produced "Project not found" 404s whenever its UUID was referenced.
-- Real projects are now created on first login by /api/auth/me.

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

-- PII audit flag: TRUE when PII was detected in the original user message.
-- content always stores the original (unmasked) text so dashboard owners can debug.
ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS pii_detected BOOLEAN NOT NULL DEFAULT FALSE;

-- Phase B: Add session_id to queries for linking analytics to conversations
DO $$ BEGIN
    ALTER TABLE queries ADD COLUMN session_id UUID REFERENCES chat_sessions(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase C: Billing — plans, subscriptions, usage tracking
-- The plans catalogue. Created ONCE (IF NOT EXISTS) and PERSISTED across boots.
-- Limits/features are kept in sync by the seed further below (ON CONFLICT DO
-- UPDATE), but price_usd_cents/price_inr_paise/discount_percent/discount_label
-- and `active` are admin-managed (Admin -> Pricing) and deliberately survive the
-- re-seed. (Historically this table was DROP + recreated every boot, which wiped
-- admin pricing on every deploy — that is intentionally no longer done.)
CREATE TABLE IF NOT EXISTS plans (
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
    queries_included      INT NOT NULL DEFAULT 0,
    is_one_time           BOOLEAN NOT NULL DEFAULT TRUE,
    is_addon              BOOLEAN NOT NULL DEFAULT FALSE,
    razorpay_plan_id      TEXT,
    active                BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order            INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                  UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_id                  TEXT NOT NULL REFERENCES plans(id),
    stripe_subscription_id   TEXT,  -- dormant (Stripe re-enable later)
    razorpay_subscription_id TEXT,  -- active gateway: monthly subscriptions
    stripe_customer_id       TEXT,
    status                   TEXT NOT NULL DEFAULT 'active',
    current_period_start     TIMESTAMPTZ,
    current_period_end       TIMESTAMPTZ,
    remaining_queries        INT NOT NULL DEFAULT 25,
    total_queries_purchased  INT NOT NULL DEFAULT 0,
    total_queries_used       INT NOT NULL DEFAULT 0,
    last_paid_plan_id        TEXT,
    -- Admin per-user overrides (migration 024)
    is_unlimited             BOOLEAN NOT NULL DEFAULT FALSE,
    custom_plan              BOOLEAN NOT NULL DEFAULT FALSE,
    custom_monthly_inr_paise INTEGER,
    custom_note              TEXT,
    -- Pay-as-you-go prepaid wallet (migration 024)
    payg_enabled               BOOLEAN NOT NULL DEFAULT FALSE,
    payg_rate_paise_per_query  INTEGER NOT NULL DEFAULT 83,
    payg_balance_paise         INTEGER NOT NULL DEFAULT 0,
    payg_queries_used          INTEGER NOT NULL DEFAULT 0,
    payg_charged_paise         INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Custom-plan negotiation tickets (migration 024): customers request more
-- queries / lower cost / pay-as-you-go / other; admin reviews + applies real
-- changes to the user's subscription.
CREATE TABLE IF NOT EXISTS custom_plan_requests (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_type      TEXT NOT NULL
                      CHECK (request_type IN ('more_queries','cost_concern','pay_as_you_go','other')),
    message           TEXT NOT NULL,
    requested_queries INTEGER,
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','under_review','offer_made','accepted','rejected','closed')),
    admin_response    TEXT,
    admin_id          UUID,
    current_plan_id   TEXT,
    current_remaining INTEGER,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_custom_plan_requests_user ON custom_plan_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_custom_plan_requests_status ON custom_plan_requests(status);

CREATE UNIQUE INDEX IF NOT EXISTS idx_subscriptions_user_id ON subscriptions(user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_stripe_subscription_id ON subscriptions(stripe_subscription_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_razorpay_sub_id ON subscriptions(razorpay_subscription_id);

-- Phase Query-Packs: every paid purchase writes one row.  payment_id is the
-- gateway-side identifier (Stripe PI / PhonePe transactionId) and is what we
-- use for idempotency — a webhook firing twice with the same (gateway,
-- payment_id) is a no-op.
CREATE TABLE IF NOT EXISTS transactions (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_id          TEXT NOT NULL REFERENCES plans(id),
    plan_name        TEXT NOT NULL,
    amount_paid      INTEGER NOT NULL,           -- minor units (cents/paise)
    currency         TEXT NOT NULL,
    queries_added    INTEGER NOT NULL,
    payment_gateway  TEXT NOT NULL CHECK (payment_gateway IN ('stripe', 'phonepe', 'gpay', 'razorpay')),
    payment_id       TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'success', 'failed', 'refunded')),
    error            TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT transactions_gateway_pid_uniq UNIQUE (payment_gateway, payment_id)
);

CREATE INDEX IF NOT EXISTS idx_transactions_user_id ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_transactions_status ON transactions(status);
CREATE INDEX IF NOT EXISTS idx_transactions_created_at ON transactions(created_at DESC);

-- Legacy usage_tracking kept around for analytics; new query consumption now
-- decrements subscriptions.remaining_queries instead of writing here.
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

-- Notifications: per-user dashboard alerts (limits, widget, handoff, analytics,
-- customization, training). project_id is optional so account-wide events fit.
CREATE TABLE IF NOT EXISTS notifications (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  UUID REFERENCES projects(id) ON DELETE CASCADE,
    category    TEXT NOT NULL
                CHECK (category IN (
                    'limits', 'widget', 'handoff', 'analytics',
                    'customization', 'training', 'system'
                )),
    severity    TEXT NOT NULL DEFAULT 'info'
                CHECK (severity IN ('info', 'success', 'warning', 'error')),
    title       TEXT NOT NULL,
    description TEXT,
    link        TEXT,
    metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    read_at     TIMESTAMPTZ,
    dedupe_key  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_created
    ON notifications(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread
    ON notifications(user_id) WHERE read_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_notifications_dedupe
    ON notifications(user_id, dedupe_key, created_at DESC)
    WHERE dedupe_key IS NOT NULL;

-- Reviews: per-user product feedback. One row per user — re-submission
-- updates the existing row (see UNIQUE index below). attachment holds an
-- optional base64 data URL (capped on the API layer) for bug-report shots.
CREATE TABLE IF NOT EXISTS reviews (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating       INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    category     TEXT NOT NULL
                 CHECK (category IN ('general', 'feature', 'bug', 'billing', 'other')),
    review_text  TEXT NOT NULL,
    attachment   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_reviews_user_uniq ON reviews(user_id);
CREATE INDEX IF NOT EXISTS idx_reviews_created_at ON reviews(created_at DESC);

-- Admin flag — gates the admin-only complaint PATCH endpoints. Set manually
-- by ops; no signup path.
DO $$ BEGIN
    ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT FALSE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Complaints / support tickets. ticket_id is sequence-backed for the
-- human-readable TKT-00001 format.
CREATE SEQUENCE IF NOT EXISTS complaints_ticket_seq START 1;

CREATE TABLE IF NOT EXISTS complaints (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id       TEXT NOT NULL UNIQUE,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    complaint_type  TEXT NOT NULL
                    CHECK (complaint_type IN (
                        'technical', 'billing', 'access',
                        'feature_broken', 'privacy', 'downtime', 'other'
                    )),
    subject         TEXT NOT NULL,
    description     TEXT NOT NULL,
    priority        TEXT NOT NULL DEFAULT 'medium'
                    CHECK (priority IN ('low', 'medium', 'high')),
    attachment      TEXT,
    status          TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    admin_response  TEXT,
    status_history  JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_complaints_user_created
    ON complaints(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_complaints_status
    ON complaints(status, created_at DESC);

-- Specific Questions: hardcoded Q&A pairs. A user message matching
-- ``question`` (or any string in ``variants``) bypasses the LLM and returns
-- ``answer`` verbatim. See server/channels/pipeline.py:_lookup_canned_answer.
CREATE TABLE IF NOT EXISTS specific_questions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    variants    JSONB NOT NULL DEFAULT '[]'::jsonb,
    answer      TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_specific_questions_project
    ON specific_questions(project_id, created_at DESC);

-- Phase 5: Onboarding tracking — marks when a user has completed the first-time wizard
DO $$ BEGIN
    ALTER TABLE users ADD COLUMN onboarding_completed BOOLEAN NOT NULL DEFAULT FALSE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Phase Billing: the expanded 7-tier plan columns now live in the single
-- CREATE TABLE IF NOT EXISTS plans above (created once, persisted across boots).
-- The seed below keeps limits/features in sync via ON CONFLICT DO UPDATE while
-- leaving admin-managed pricing (price/discount/active) untouched. The old
-- "DROP TABLE plans CASCADE; CREATE TABLE plans" that ran here every boot was
-- removed because it wiped all admin pricing on every deploy.

-- Pricing model (migration 023): Free is a one-time 25-query trial; paid tiers
-- are MONTHLY subscriptions whose quota resets on renewal (use-it-or-lose-it).
-- 'topup' is a paid-only $1/100-query add-on (is_addon = TRUE) that shares the
-- balance and therefore expires at the next renewal.
-- INR uses fixed conversion (₹83 / $1 — see config: usd_to_inr_rate).
INSERT INTO plans (
    id, name, query_limit, document_limit, project_limit, max_file_size_mb,
    max_api_keys, max_scrape_pages, rate_limit_per_min, allow_streaming,
    allow_handoff, allow_export, allow_remove_branding, allow_custom_css,
    allow_url_scraping, analytics_level, themes_available, support_level,
    price_usd_cents, price_inr_paise, queries_included, is_one_time,
    is_addon, sort_order
) VALUES
('free',     'Free',     25,    3,   1,  1,   0,  5,    5,   FALSE, FALSE, FALSE, FALSE, FALSE, TRUE,  'basic',       'limited', 'none',           0,    0,      25,    TRUE,  FALSE, 0),
('starter',  'Starter',  1000,  20,  2,  25,  1,  20,   20,  TRUE,  FALSE, FALSE, FALSE, FALSE, TRUE,  'basic',       'all',     'email',          500,  41500,  1000,  FALSE, FALSE, 1),
('basic',    'Basic',    2500,  40,  4,  25,  2,  50,   30,  TRUE,  TRUE,  FALSE, FALSE, FALSE, TRUE,  'basic',       'all',     'email',          1000, 83000,  2500,  FALSE, FALSE, 2),
('standard', 'Standard', 6000,  80,  6,  50,  4,  100,  40,  TRUE,  TRUE,  TRUE,  FALSE, FALSE, TRUE,  'full',        'all',     'email',          2000, 166000, 6000,  FALSE, FALSE, 3),
('pro',      'Pro',      15000, 150, 8,  100, 10, 250,  60,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  'full_export', 'all',     'priority_email', 4000, 332000, 15000, FALSE, FALSE, 4),
('business', 'Business', 40000, 500, 10, 250, 50, 1000, 120, TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  'full_export', 'all',     'slack',          8000, 664000, 40000, FALSE, FALSE, 5),
('topup',    'Top-up (100 queries)', 100, 0, 0, 0, 0, 0,  0,   FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, 'basic',       'limited', 'none',           100,  8300,   100,   TRUE,  TRUE,  99)
ON CONFLICT (id) DO UPDATE SET
    name=EXCLUDED.name, query_limit=EXCLUDED.query_limit, document_limit=EXCLUDED.document_limit,
    project_limit=EXCLUDED.project_limit, max_file_size_mb=EXCLUDED.max_file_size_mb,
    max_api_keys=EXCLUDED.max_api_keys, max_scrape_pages=EXCLUDED.max_scrape_pages,
    rate_limit_per_min=EXCLUDED.rate_limit_per_min,
    allow_streaming=EXCLUDED.allow_streaming, allow_handoff=EXCLUDED.allow_handoff,
    allow_export=EXCLUDED.allow_export, allow_remove_branding=EXCLUDED.allow_remove_branding,
    allow_custom_css=EXCLUDED.allow_custom_css, allow_url_scraping=EXCLUDED.allow_url_scraping,
    analytics_level=EXCLUDED.analytics_level, themes_available=EXCLUDED.themes_available,
    support_level=EXCLUDED.support_level, sort_order=EXCLUDED.sort_order,
    queries_included=EXCLUDED.queries_included, is_one_time=EXCLUDED.is_one_time,
    is_addon=EXCLUDED.is_addon;
-- NOTE: price_usd_cents, price_inr_paise, discount_percent, discount_label and
-- `active` are deliberately NOT in the DO UPDATE above. They are admin-managed
-- (Admin → Pricing) and must survive this re-seed on every boot. The seed sets
-- their INITIAL value only when a plan row is first created.

-- Admin-managed pricing discounts (durable; defaults applied on first insert).
DO $$ BEGIN ALTER TABLE plans ADD COLUMN discount_percent INT NOT NULL DEFAULT 0; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE plans ADD COLUMN discount_label TEXT; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
-- Optional discount expiry date (inclusive). When set and past, the discount
-- auto-disables everywhere (charges + display) via _disc_pct().
DO $$ BEGIN ALTER TABLE plans ADD COLUMN discount_until DATE; EXCEPTION WHEN duplicate_column THEN NULL; END $$;
-- The exact amount (paise) the cached razorpay_plan_id was created for. Razorpay
-- subscription Plans are immutable, so we key the cache on the charged amount:
-- when the effective price changes (a discount is enabled OR auto-expires when
-- discount_until passes), this stops matching and _ensure_razorpay_plan() creates
-- a fresh plan at the new amount. Without it, a plan minted during a now-ended
-- offer kept charging the discounted price. NULL = unknown → always recreate.
DO $$ BEGIN ALTER TABLE plans ADD COLUMN razorpay_plan_amount_paise INT; EXCEPTION WHEN duplicate_column THEN NULL; END $$;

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
    channel    TEXT NOT NULL,
    -- Slack: { "workspace_id": "T123", "workspace_name": "Acme", "bot_token": "xoxb-...",
    --          "channel_ids": ["C123"], "bot_user_id": "U123" }
    config     JSONB NOT NULL DEFAULT '{}',
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'disconnected', 'error')),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(project_id, channel)
);

CREATE INDEX IF NOT EXISTS idx_channel_connections_project ON channel_connections(project_id);

-- Drop old channel check so integrations hub can use arbitrary integration IDs
DO $$ BEGIN
    ALTER TABLE channel_connections DROP CONSTRAINT IF EXISTS channel_connections_channel_check;
EXCEPTION WHEN others THEN NULL;
END $$;

-- Phase 4: Map channel-specific conversation IDs to BotPlexus sessions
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

-- =============================================================================
-- Phase Agentic: bot_type discriminator, workspace tools, secrets, tool log
-- =============================================================================

-- 1. Discriminator column on projects
DO $$ BEGIN
    ALTER TABLE projects
        ADD COLUMN bot_type TEXT NOT NULL DEFAULT 'rag_faq'
            CHECK (bot_type IN ('rag_faq', 'agentic'));
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- 2. allow_agentic feature flag on plans
DO $$ BEGIN
    ALTER TABLE plans ADD COLUMN allow_agentic BOOLEAN NOT NULL DEFAULT FALSE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Pro and Business can create agentic bots (scale/enterprise are not seeded)
UPDATE plans SET allow_agentic = TRUE
    WHERE id IN ('pro', 'business');

-- 3. Workspace tools — LLM-callable tool definitions per project
CREATE TABLE IF NOT EXISTS workspace_tools (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id            UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name                  TEXT NOT NULL,
    description           TEXT,
    kind                  TEXT NOT NULL CHECK (kind IN ('http', 'openapi', 'builtin')),
    spec                  JSONB NOT NULL DEFAULT '{}',
    input_schema          JSONB NOT NULL DEFAULT '{"type":"object","properties":{}}',
    requires_confirmation BOOLEAN NOT NULL DEFAULT FALSE,
    enabled               BOOLEAN NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX IF NOT EXISTS idx_workspace_tools_project
    ON workspace_tools(project_id) WHERE enabled = TRUE;

-- SSRF allowlist: non-null non-empty array restricts outbound calls to matching domains
ALTER TABLE workspace_tools
    ADD COLUMN IF NOT EXISTS allowed_domains TEXT[];

-- Per-tool HTTP timeout (milliseconds); range 1 000–60 000
ALTER TABLE workspace_tools
    ADD COLUMN IF NOT EXISTS timeout_ms INTEGER NOT NULL DEFAULT 15000;

-- Idempotency guard: tools that modify external state get an Idempotency-Key header on every HTTP call
ALTER TABLE workspace_tools
    ADD COLUMN IF NOT EXISTS is_destructive BOOLEAN NOT NULL DEFAULT FALSE;

-- 4. Workspace secrets — encrypted credentials referenced by tool specs
CREATE TABLE IF NOT EXISTS workspace_secrets (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    ciphertext BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX IF NOT EXISTS idx_workspace_secrets_project
    ON workspace_secrets(project_id);

-- 5. Tool execution log — one row per tool invocation inside an agent turn
CREATE TABLE IF NOT EXISTS tool_executions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES chat_sessions(id) ON DELETE SET NULL,
    tool_id         UUID REFERENCES workspace_tools(id) ON DELETE SET NULL,
    arguments       JSONB,
    result          JSONB,
    status          TEXT CHECK (status IN ('ok', 'error', 'denied', 'timeout')),
    latency_ms      INT,
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tool_executions_project
    ON tool_executions(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tool_executions_conversation
    ON tool_executions(conversation_id) WHERE conversation_id IS NOT NULL;

-- Turn correlation: link every tool_executions row to its parent agentic turn
ALTER TABLE tool_executions
    ADD COLUMN IF NOT EXISTS turn_id UUID;

CREATE INDEX IF NOT EXISTS idx_tool_executions_turn
    ON tool_executions(turn_id) WHERE turn_id IS NOT NULL;

-- Turn correlation: link every message to its parent agentic turn (NULL for FAQ bots)
ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS turn_id UUID;

CREATE INDEX IF NOT EXISTS idx_messages_turn
    ON messages(turn_id) WHERE turn_id IS NOT NULL;

-- 6. Agentic turn summary — one row per run_agentic_turn invocation
CREATE TABLE IF NOT EXISTS agentic_turns (
    turn_id     UUID PRIMARY KEY,
    project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    customer_id UUID REFERENCES customers(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    tokens      JSONB NOT NULL DEFAULT '{}',
    cost_usd    NUMERIC(12, 8),
    iterations  INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'completed',
    error       TEXT
);

CREATE INDEX IF NOT EXISTS idx_agentic_turns_project
    ON agentic_turns(project_id, created_at DESC);

-- RLS for new tables (same bypass pattern as existing tables)
ALTER TABLE workspace_tools ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_tools FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_workspace_tools_project_isolation ON workspace_tools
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

ALTER TABLE workspace_secrets ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_secrets FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_workspace_secrets_project_isolation ON workspace_secrets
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

ALTER TABLE tool_executions ENABLE ROW LEVEL SECURITY;
ALTER TABLE tool_executions FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_tool_executions_project_isolation ON tool_executions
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

-- =============================================================================
-- Phase Agentic Pipeline: guardrails + pending turns
-- =============================================================================

-- Workspace guardrails — regex-based content filtering per project
CREATE TABLE IF NOT EXISTS workspace_guardrails (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id    UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    pattern       TEXT NOT NULL,
    action        TEXT NOT NULL CHECK (action IN ('block', 'warn')),
    response_text TEXT NOT NULL DEFAULT 'I cannot help with that.',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_workspace_guardrails_project
    ON workspace_guardrails(project_id);

ALTER TABLE workspace_guardrails ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_guardrails FORCE  ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY rls_workspace_guardrails_project_isolation ON workspace_guardrails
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

-- Pending turns — agentic turns paused awaiting user tool-call confirmation
CREATE TABLE IF NOT EXISTS pending_turns (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    session_id   UUID REFERENCES chat_sessions(id) ON DELETE CASCADE,
    messages     JSONB NOT NULL,
    tool_call_id TEXT NOT NULL,
    tool_name    TEXT NOT NULL,
    arguments    JSONB NOT NULL DEFAULT '{}',
    expires_at   TIMESTAMPTZ NOT NULL DEFAULT now() + INTERVAL '10 minutes',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_pending_turns_project_expires
    ON pending_turns(project_id, expires_at);

-- =============================================================================
-- Phase Agentic Quota: per-plan call limits and tool limits
-- =============================================================================

-- max_agentic_tools_per_project: cap on workspace_tools rows per project
DO $$ BEGIN
    ALTER TABLE plans ADD COLUMN max_agentic_tools_per_project INT NOT NULL DEFAULT 0;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- max_agentic_calls_per_month: monthly tool-execution budget per subscription
DO $$ BEGIN
    ALTER TABLE plans ADD COLUMN max_agentic_calls_per_month INT NOT NULL DEFAULT 0;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Set quota values per plan tier
UPDATE plans SET max_agentic_tools_per_project = 0,  max_agentic_calls_per_month = 0
    WHERE id IN ('free', 'starter');
UPDATE plans SET max_agentic_tools_per_project = 10, max_agentic_calls_per_month = 5000
    WHERE id = 'pro';
UPDATE plans SET max_agentic_tools_per_project = 50, max_agentic_calls_per_month = 50000
    WHERE id = 'business';

-- =============================================================================
-- Phase Customer Identity: customers, customer_memory, identity_secret
-- =============================================================================

-- Verified customers with persistent memory (populated via BotPlexus.identify())
CREATE TABLE IF NOT EXISTS customers (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    external_id  TEXT,
    email        TEXT,
    name         TEXT,
    phone        TEXT,
    metadata     JSONB NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_customers_project ON customers(project_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_email
    ON customers(project_id, email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_external_id
    ON customers(project_id, external_id) WHERE external_id IS NOT NULL;

-- Persistent key-value memory written by the agent or manually
CREATE TABLE IF NOT EXISTS customer_memory (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,
    value       JSONB NOT NULL,
    source      TEXT NOT NULL DEFAULT 'manual'
                CHECK (source IN ('tool_call', 'manual', 'summary')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (customer_id, key)
);

CREATE INDEX IF NOT EXISTS idx_customer_memory_customer ON customer_memory(customer_id, key);

-- Link chat sessions to their resolved customer
DO $$ BEGIN
    ALTER TABLE chat_sessions ADD COLUMN customer_id UUID REFERENCES customers(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_chat_sessions_customer
    ON chat_sessions(customer_id) WHERE customer_id IS NOT NULL;

-- Per-project HMAC-SHA256 secret for verifying identity JWTs
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN identity_secret TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Per-project agentic model selection (gpt-4o, gpt-4o-mini, gpt-5)
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN agentic_model TEXT NOT NULL DEFAULT 'gpt-4o';
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Per-project per-customer hourly agentic turn rate limit (default 30 turns/hour)
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN per_customer_hourly_limit INTEGER NOT NULL DEFAULT 30;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Per-project strict safety rules toggle (default true — rules injected into system prompt)
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN strict_rules BOOLEAN NOT NULL DEFAULT TRUE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Embed allowlist: list of host suffixes (e.g. "acme.com") the widget snippet
-- may be embedded on. Empty array = allow everywhere (back-compat default).
-- Enforced by /api/widget/query against the Origin header.
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN allowed_origins TEXT[] NOT NULL DEFAULT '{}'::TEXT[];
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- Agent eval cases: reusable (name, message, expected_tool_calls, expected_keywords)
CREATE TABLE IF NOT EXISTS agent_eval_cases (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name                TEXT NOT NULL,
    user_message        TEXT NOT NULL,
    expected_tool_calls TEXT[] NOT NULL DEFAULT '{}',
    expected_keywords   TEXT[] NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_eval_cases_project ON agent_eval_cases(project_id);

-- Agent eval runs: one row per (run_id, case_id) — run_id groups a single "Run all" execution
CREATE TABLE IF NOT EXISTS agent_eval_runs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id              UUID NOT NULL,
    project_id          UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    system_prompt_hash  TEXT NOT NULL DEFAULT '',
    case_id             UUID NOT NULL REFERENCES agent_eval_cases(id) ON DELETE CASCADE,
    passed              BOOLEAN NOT NULL,
    actual_response     TEXT NOT NULL DEFAULT '',
    actual_tool_calls   TEXT[] NOT NULL DEFAULT '{}',
    tokens              INTEGER NOT NULL DEFAULT 0,
    cost_usd            NUMERIC(10,6) NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_eval_runs_project_run ON agent_eval_runs(project_id, run_id, created_at DESC);

-- Egress log: append-only record of every outbound HTTP call made by the tool executor
-- url_path only — no query string — so secrets embedded in query params are never stored.
CREATE TABLE IF NOT EXISTS tool_egress_log (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id     UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    turn_id        UUID,
    tool_id        UUID REFERENCES workspace_tools(id) ON DELETE SET NULL,
    method         TEXT NOT NULL,
    url_hostname   TEXT NOT NULL,
    url_path       TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('ok', 'error', 'timeout', 'denied')),
    bytes_sent     INTEGER NOT NULL DEFAULT 0,
    bytes_received INTEGER NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tool_egress_log_project_time
    ON tool_egress_log(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tool_egress_log_hostname
    ON tool_egress_log(project_id, url_hostname, created_at DESC);

-- Webhook receiver: inbound events delivered to public per-tool endpoints
-- Ring buffer — only the last 50 events per tool are kept.
CREATE TABLE IF NOT EXISTS tool_webhook_events (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    tool_id     UUID NOT NULL REFERENCES workspace_tools(id) ON DELETE CASCADE,
    payload     JSONB NOT NULL DEFAULT '{}',
    headers     JSONB NOT NULL DEFAULT '{}',
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tool_webhook_events_tool
    ON tool_webhook_events(tool_id, received_at DESC);

-- Expand workspace_tools.kind to include webhook_receiver
DO $$ BEGIN
    ALTER TABLE workspace_tools
        DROP CONSTRAINT IF EXISTS workspace_tools_kind_check;
    ALTER TABLE workspace_tools
        ADD CONSTRAINT workspace_tools_kind_check
        CHECK (kind IN ('http', 'openapi', 'builtin', 'webhook_receiver'));
EXCEPTION WHEN others THEN NULL;
END $$;

-- Phase Handoff-Config (migration 015): per-project handoff toggle + triggers
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN handoff_enabled BOOLEAN NOT NULL DEFAULT FALSE;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN handoff_triggers JSONB NOT NULL DEFAULT '[]'::jsonb;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;
DO $$ BEGIN
    ALTER TABLE projects ADD COLUMN handoff_fallback_message TEXT;
EXCEPTION WHEN duplicate_column THEN NULL;
END $$;

-- ── Email marketing / outreach campaigns (admin console) ────────────────────
-- A campaign is a subject + HTML body sent to an imported recipient list.
-- Sending is drip/rate-limited with a per-day cap; every send checks the global
-- suppression list and every email carries an unsubscribe link.
CREATE TABLE IF NOT EXISTS email_campaigns (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body_html   TEXT NOT NULL DEFAULT '',
    from_name   TEXT NOT NULL DEFAULT 'BotPlexus',
    status      TEXT NOT NULL DEFAULT 'draft',   -- draft | sending | paused | done
    daily_cap   INT  NOT NULL DEFAULT 200,
    sent_today  INT  NOT NULL DEFAULT 0,
    sent_day    DATE,
    created_by  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS email_recipients (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES email_campaigns(id) ON DELETE CASCADE,
    email       TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | failed | unsubscribed | skipped
    error       TEXT,
    unsub_token TEXT NOT NULL DEFAULT '',
    sent_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (campaign_id, email)
);
CREATE INDEX IF NOT EXISTS idx_email_recipients_campaign_status
    ON email_recipients(campaign_id, status);
CREATE INDEX IF NOT EXISTS idx_email_recipients_unsub
    ON email_recipients(unsub_token);

-- Global opt-out / bounce list. An address here is never emailed again by any
-- campaign. Honoured at import time AND at send time.
CREATE TABLE IF NOT EXISTS email_suppression (
    email      TEXT PRIMARY KEY,
    reason     TEXT NOT NULL DEFAULT 'unsubscribed',  -- unsubscribed | bounced | manual | complaint
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
