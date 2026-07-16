"""Make users.email non-unique (fix multi-provider login 500).

A single person can hold several Supabase identities that share one email but
have distinct Supabase user ids: an email/password signup, "Continue with
Google", and "Continue with GitHub" are three separate identities. The app keys
every user on their Supabase id (the PK), never on email — so email only needs a
plain lookup index.

The old UNIQUE(email) index (``idx_users_email``) broke this: after signing in
with one provider (which inserts a row carrying the email), signing in with a
second provider arrives with a *new* id but the *same* email, and the upsert in
``/api/auth/me`` — which only guards ``ON CONFLICT (id)`` — hits the unique-email
index and 500s (``asyncpg.exceptions.UniqueViolationError`` →
"We couldn't load your account just now"). This drops the UNIQUE index and
recreates it non-unique.
"""
from __future__ import annotations

from typing import Union

from alembic import op

revision: str = "025"
down_revision: Union[str, None] = "024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop the unique index and recreate it as a plain (non-unique) lookup index.
    op.execute("DROP INDEX IF EXISTS idx_users_email")
    op.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)")


def downgrade() -> None:
    # Restore the historical UNIQUE index. Note: this will fail if duplicate
    # emails now exist (which is exactly the state this migration permits), so a
    # downgrade is only safe on a dataset with no cross-provider email overlap.
    op.execute("DROP INDEX IF EXISTS idx_users_email")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email)")
