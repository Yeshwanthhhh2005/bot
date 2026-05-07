"""Add agentic_model column to projects.

Revision ID: 005
Revises: 004
Create Date: 2026-04-25 00:00:00.000000

Allows per-project model selection for the agentic loop.
Existing rows default to 'gpt-4o' (the previous hard-coded value).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "agentic_model",
            sa.Text(),
            server_default="gpt-4o",
            nullable=False,
            comment="OpenAI model used by the agentic loop (gpt-4o, gpt-4o-mini, gpt-5).",
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "agentic_model")
