"""Per-project retention and per-tenant monthly USD spend cap.

Adds:
  projects.retention_days        — auto-purge horizon for chat / egress / audit
  projects.monthly_usd_budget    — hard ceiling on LLM spend per calendar month
"""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "013"
down_revision: Union[str, None] = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("retention_days", sa.Integer(), nullable=True),
    )
    op.add_column(
        "projects",
        sa.Column(
            "monthly_usd_budget",
            sa.Numeric(precision=10, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_chat_sessions_project_created",
        "chat_sessions",
        ["project_id", sa.text("created_at DESC")],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("idx_chat_sessions_project_created", table_name="chat_sessions")
    op.drop_column("projects", "monthly_usd_budget")
    op.drop_column("projects", "retention_days")
