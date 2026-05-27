"""Add notifications table for the dashboard notifications system.

Notifications are scoped per user (the business account owner). Each row also
optionally references a project so events can be filtered by workspace. The
dedupe_key + 30-minute idempotency window prevents the same threshold/event
from spamming the bell on repeated triggers (e.g. several queries in a row
that each cross the 80% threshold).
"""
from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "017"
down_revision: Union[str, None] = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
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
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_notifications_user_created "
        "ON notifications(user_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_notifications_user_unread "
        "ON notifications(user_id) WHERE read_at IS NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_notifications_dedupe "
        "ON notifications(user_id, dedupe_key, created_at DESC) "
        "WHERE dedupe_key IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notifications")
