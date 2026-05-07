"""Add strict_rules boolean column to projects (default TRUE)."""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "strict_rules",
            sa.Boolean(),
            server_default=sa.text("TRUE"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "strict_rules")
