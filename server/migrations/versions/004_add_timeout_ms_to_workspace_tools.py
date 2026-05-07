"""Add timeout_ms column to workspace_tools.

Revision ID: 004
Revises: 003
Create Date: 2026-04-25 00:00:00.000000

Each tool can now specify its own HTTP timeout in milliseconds (1 000–60 000).
Existing rows default to 15 000 ms (the previous hard-coded value), so there
is no behaviour change for tools that have not been explicitly configured.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "workspace_tools",
        sa.Column(
            "timeout_ms",
            sa.Integer(),
            server_default="15000",
            nullable=False,
            comment="Per-tool HTTP timeout in milliseconds (1 000–60 000).",
        ),
    )


def downgrade() -> None:
    op.drop_column("workspace_tools", "timeout_ms")
