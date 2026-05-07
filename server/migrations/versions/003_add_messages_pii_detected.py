"""Add pii_detected flag to messages table.

Revision ID: 003
Revises: 002
Create Date: 2026-04-24 00:00:00.000000

The content column always stores the original (unmasked) user text so
dashboard owners can audit and debug PII incidents.  The pii_detected flag
records whether the agentic path detected PII in that message, which controls
which rows need careful access-control review.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "pii_detected",
            sa.Boolean(),
            server_default="false",
            nullable=False,
            comment=(
                "True when PII was found in the original user message. "
                "content stores the unmasked original for debugging."
            ),
        ),
    )


def downgrade() -> None:
    op.drop_column("messages", "pii_detected")
