"""User-raised complaints / support tickets.

Each row is one ticket; an immutable JSONB history tracks every status
transition + admin response so the timeline view can reconstruct what
happened without a separate audit table.

We also add ``users.is_admin`` so the admin-only PATCH endpoints have a
gate. The flag is set manually in the DB by ops — there's no signup UI
for it.
"""
from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "019"
down_revision: Union[str, None] = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Admin flag (no-op when the column already exists, e.g. on re-runs).
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT FALSE;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$
        """
    )

    # Sequence powering human-readable ticket IDs (TKT-00001, TKT-00002, …).
    # Sequence-backed because UPSERT/INSERT-only writes still need a monotonic
    # number — uuids would be globally unique but not user-friendly to quote
    # in support emails.
    op.execute(
        "CREATE SEQUENCE IF NOT EXISTS complaints_ticket_seq START 1"
    )

    op.execute(
        """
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
            -- JSONB array of {status, at (iso8601), note?} entries appended in
            -- order. The first entry is the initial 'open' on creation.
            status_history  JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_complaints_user_created "
        "ON complaints(user_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_complaints_status "
        "ON complaints(status, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS complaints")
    op.execute("DROP SEQUENCE IF EXISTS complaints_ticket_seq")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS is_admin")
