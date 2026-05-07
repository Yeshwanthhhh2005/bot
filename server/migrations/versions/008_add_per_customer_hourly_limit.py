"""Add per_customer_hourly_limit to projects.

Revision ID: 008
Revises: 007
Create Date: 2026-04-26 00:00:00.000000

Adds:
  - projects.per_customer_hourly_limit  — max agentic turns per customer per hour (default 30)
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "per_customer_hourly_limit",
            sa.Integer(),
            server_default="30",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "per_customer_hourly_limit")
