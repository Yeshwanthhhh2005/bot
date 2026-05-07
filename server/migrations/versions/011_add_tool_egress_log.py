"""Add tool_egress_log table — append-only outbound HTTP call audit trail."""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "011"
down_revision: Union[str, None] = "010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_egress_log",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("turn_id", sa.UUID(), nullable=True),
        sa.Column("tool_id", sa.UUID(), nullable=True),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("url_hostname", sa.Text(), nullable=False),
        sa.Column("url_path", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            sa.CheckConstraint("status IN ('ok','error','timeout','denied')"),
            nullable=False,
        ),
        sa.Column("bytes_sent", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bytes_received", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.TIMESTAMPTZ(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["workspace_tools.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_tool_egress_log_project_time",
        "tool_egress_log",
        ["project_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "idx_tool_egress_log_hostname",
        "tool_egress_log",
        ["project_id", "url_hostname", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )


def downgrade() -> None:
    op.drop_index("idx_tool_egress_log_hostname", table_name="tool_egress_log")
    op.drop_index("idx_tool_egress_log_project_time", table_name="tool_egress_log")
    op.drop_table("tool_egress_log")
