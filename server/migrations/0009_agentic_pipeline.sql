-- Migration 0009: agentic pipeline tables
-- Adds workspace_guardrails and pending_turns.
-- Idempotent: uses CREATE TABLE IF NOT EXISTS and IF NOT EXISTS indexes.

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
