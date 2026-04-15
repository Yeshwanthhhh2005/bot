"""Initial schema baseline

Revision ID: 001
Revises: None
Create Date: 2026-04-10
"""
from typing import Sequence, Union
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # This is a baseline migration. The schema already exists in production
    # via schema.sql. All statements use IF NOT EXISTS / DO $$ guards
    # so they are safe to run against existing databases.
    #
    # For existing databases: run `alembic stamp 001` to mark as current
    # without executing anything.
    #
    # For new databases: this creates the full schema from scratch.
    op.execute(open("server/schema.sql").read())


def downgrade() -> None:
    # Downgrading the initial schema is not supported.
    # To reset: drop the database and recreate.
    pass
