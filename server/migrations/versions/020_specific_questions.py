"""Specific Questions table — hardcoded Q&A pairs for the chatbot.

A user message matching the ``question`` field (or any string in
``variants``) short-circuits the LLM pipeline and returns ``answer``
verbatim. See ``server.channels.pipeline._lookup_canned_answer``.
"""
from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "020"
down_revision: Union[str, None] = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS specific_questions (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            question    TEXT NOT NULL,
            variants    JSONB NOT NULL DEFAULT '[]'::jsonb,
            answer      TEXT NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_specific_questions_project "
        "ON specific_questions(project_id, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS specific_questions")
