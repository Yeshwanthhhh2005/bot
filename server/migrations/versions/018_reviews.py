"""User-submitted product reviews / feedback.

One row per user (UPSERT semantics — re-submitting replaces). The optional
``attachment`` column holds a base64 data URL (capped at ~2 MB on the API
layer); storing it inline keeps the path simple and avoids a separate
storage backend round-trip for the rare-ish case of bug-report screenshots.
"""
from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "018"
down_revision: Union[str, None] = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS reviews (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            rating       INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            category     TEXT NOT NULL
                         CHECK (category IN
                             ('general', 'feature', 'bug', 'billing', 'other')),
            review_text  TEXT NOT NULL,
            attachment   TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    # One review per user — re-submission updates the existing row.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_reviews_user_uniq ON reviews(user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_reviews_created_at ON reviews(created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS reviews")
