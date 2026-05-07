"""Add tool_webhook_events table and webhook_receiver tool kind."""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_webhook_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("tool_id", sa.UUID(), nullable=False),
        sa.Column("payload", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("headers", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("received_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["workspace_tools.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_tool_webhook_events_tool",
        "tool_webhook_events",
        ["tool_id", sa.text("received_at DESC")],
    )

    # Expand kind CHECK to include webhook_receiver
    op.execute("ALTER TABLE workspace_tools DROP CONSTRAINT IF EXISTS workspace_tools_kind_check")
    op.execute(
        "ALTER TABLE workspace_tools ADD CONSTRAINT workspace_tools_kind_check "
        "CHECK (kind IN ('http', 'openapi', 'builtin', 'webhook_receiver'))"
    )


def downgrade() -> None:
    op.drop_table("tool_webhook_events")
    op.execute("ALTER TABLE workspace_tools DROP CONSTRAINT IF EXISTS workspace_tools_kind_check")
    op.execute(
        "ALTER TABLE workspace_tools ADD CONSTRAINT workspace_tools_kind_check "
        "CHECK (kind IN ('http', 'openapi', 'builtin'))"
    )
