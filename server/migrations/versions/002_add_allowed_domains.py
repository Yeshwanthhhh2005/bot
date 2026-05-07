"""Add allowed_domains column to workspace_tools.

Revision ID: 002
Revises: 001
Create Date: 2026-04-23 00:00:00.000000

Adds an optional TEXT[] column that the SSRF guard uses to restrict which
domains an http/openapi tool is permitted to call.  NULL / empty array means
no domain restriction (any public host is allowed, subject to the other guards).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "workspace_tools",
        sa.Column(
            "allowed_domains",
            sa.ARRAY(sa.Text()),
            nullable=True,
            comment=(
                "Optional SSRF allowlist. When non-empty, outbound HTTP calls from this "
                "tool must target a hostname that suffix-matches one of these entries."
            ),
        ),
    )


def downgrade() -> None:
    op.drop_column("workspace_tools", "allowed_domains")
