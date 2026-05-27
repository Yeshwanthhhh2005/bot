"""Per-project handoff configuration.

Adds:
  projects.handoff_enabled           — master toggle (default off)
  projects.handoff_triggers          — JSONB list of natural-language trigger
                                       use cases (e.g. ["user asks for refund",
                                       "user is frustrated"]).
  projects.handoff_fallback_message  — bot's reply text when handoff is
                                       triggered but no live agent is on (the
                                       current platform is always async).
"""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "015"
down_revision: Union[str, None] = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "handoff_enabled",
            sa.Boolean(),
            server_default=sa.text("FALSE"),
            nullable=False,
        ),
    )
    op.add_column(
        "projects",
        sa.Column(
            "handoff_triggers",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "projects",
        sa.Column("handoff_fallback_message", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("projects", "handoff_fallback_message")
    op.drop_column("projects", "handoff_triggers")
    op.drop_column("projects", "handoff_enabled")
