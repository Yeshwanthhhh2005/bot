"""Add turn_id columns and agentic_turns table.

Revision ID: 007
Revises: 006
Create Date: 2026-04-25 00:00:00.000000

Adds:
  - tool_executions.turn_id  — correlates every tool call to its parent agentic turn
  - messages.turn_id         — same for chat messages
  - agentic_turns            — per-turn summary: tokens, cost, iterations, status
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tool_executions",
        sa.Column("turn_id", sa.UUID(), nullable=True),
    )
    op.create_index(
        "idx_tool_executions_turn",
        "tool_executions",
        ["turn_id"],
        postgresql_where=sa.text("turn_id IS NOT NULL"),
    )

    op.add_column(
        "messages",
        sa.Column("turn_id", sa.UUID(), nullable=True),
    )
    op.create_index(
        "idx_messages_turn",
        "messages",
        ["turn_id"],
        postgresql_where=sa.text("turn_id IS NOT NULL"),
    )

    op.create_table(
        "agentic_turns",
        sa.Column("turn_id", sa.UUID(), primary_key=True),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("customers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("tokens", sa.JSON(), server_default="{}", nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 8), nullable=True),
        sa.Column("iterations", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.Text(), server_default="completed", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.create_index(
        "idx_agentic_turns_project",
        "agentic_turns",
        ["project_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_table("agentic_turns")
    op.drop_index("idx_messages_turn", table_name="messages")
    op.drop_column("messages", "turn_id")
    op.drop_index("idx_tool_executions_turn", table_name="tool_executions")
    op.drop_column("tool_executions", "turn_id")
