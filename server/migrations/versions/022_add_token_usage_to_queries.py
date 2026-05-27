"""Add token-usage columns to the queries table.

Revision ID: 022
Revises: 021
Create Date: 2026-05-23 00:00:00.000000

Mirrors the per-turn cost telemetry that ``agentic_turns`` already has on
the agentic path, but for the RAG path that previously dropped
``resp.usage`` on the floor. Lets the dashboard answer:

    SELECT tier, AVG(cost_usd), SUM(cost_usd) FROM queries
    WHERE created_at >= now() - interval '30 days' GROUP BY tier;

Columns:
    prompt_tokens     int  — input tokens billed by OpenAI / Anthropic
    completion_tokens int  — output tokens
    cached_tokens     int  — subset of prompt tokens served from prompt cache
                              (OpenAI auto-cache or Anthropic ephemeral cache)
    model             text — exact model id used for the turn
    tier              text — pipeline branch: 'canned' | 'cache_hit' |
                              'smalltalk' | 'rag_lower' | 'rag_higher' |
                              'agentic' | 'self_healing' | 'strict_fallback'
    cost_usd          numeric(12, 8) — USD spend for this turn, derived from
                              the model's _COST_MAP at insert time. NULL when
                              the turn skipped the LLM entirely (Tier 1 paths).

All columns are NULL-able so existing rows survive and old code paths that
don't yet emit usage stay valid.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "022"
down_revision: Union[str, None] = "021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("queries", sa.Column("prompt_tokens", sa.Integer(), nullable=True))
    op.add_column("queries", sa.Column("completion_tokens", sa.Integer(), nullable=True))
    op.add_column("queries", sa.Column("cached_tokens", sa.Integer(), nullable=True))
    op.add_column("queries", sa.Column("model", sa.Text(), nullable=True))
    op.add_column("queries", sa.Column("tier", sa.Text(), nullable=True))
    op.add_column("queries", sa.Column("cost_usd", sa.Numeric(12, 8), nullable=True))

    # Composite index for the per-project / per-tier rollups that the
    # cost dashboard runs. (project_id, tier, created_at DESC) is the
    # natural order for "last 30 days of Tier-2 spend on this project".
    op.create_index(
        "idx_queries_project_tier_created",
        "queries",
        ["project_id", "tier", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_queries_project_tier_created", table_name="queries")
    op.drop_column("queries", "cost_usd")
    op.drop_column("queries", "tier")
    op.drop_column("queries", "model")
    op.drop_column("queries", "cached_tokens")
    op.drop_column("queries", "completion_tokens")
    op.drop_column("queries", "prompt_tokens")
