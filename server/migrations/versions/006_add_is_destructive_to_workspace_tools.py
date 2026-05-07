"""Add is_destructive column to workspace_tools.

Revision ID: 006
Revises: 005
Create Date: 2026-04-25 00:00:00.000000

When is_destructive=TRUE the agentic loop injects an Idempotency-Key header
on every HTTP call so retries after transient errors cannot double-execute
(e.g. issue a refund twice).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "workspace_tools",
        sa.Column(
            "is_destructive",
            sa.Boolean(),
            server_default="false",
            nullable=False,
            comment="When true, executor injects Idempotency-Key header to prevent double-execution on retry.",
        ),
    )


def downgrade() -> None:
    op.drop_column("workspace_tools", "is_destructive")
