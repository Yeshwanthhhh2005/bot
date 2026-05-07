-- Migration 0008: Agentic bot foundation
-- Adds bot_type discriminator, allow_agentic plan flag, and three new tables:
--   workspace_tools, workspace_secrets, tool_executions
-- Safe to run multiple times (idempotent).

-- 1. Bot-type discriminator on projects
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

UPDATE plans SET allow_agentic = TRUE
    WHERE id IN ('pro', 'business', 'scale', 'enterprise');

-- 3. Workspace tools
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

-- 4. Workspace secrets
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

-- 5. Tool execution log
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

-- 6. RLS for new tables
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
