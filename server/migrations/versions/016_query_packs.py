"""Switch billing from monthly subscriptions to one-time query packs.

Schema changes:

* subscriptions
    + remaining_queries        INT   NOT NULL DEFAULT 15   (Free tier bonus)
    + total_queries_purchased  INT   NOT NULL DEFAULT 0
    + total_queries_used       INT   NOT NULL DEFAULT 0
    + last_paid_plan_id        TEXT  NULL  (feature gating reference)

* plans
    + queries_included         INT   NOT NULL DEFAULT 0   (queries delivered
                                                           per purchase)
    + is_one_time              BOOL  NOT NULL DEFAULT TRUE

* transactions  (NEW)
    id UUID PK · user_id UUID · plan_id TEXT · amount_paid INT
    currency TEXT · queries_added INT · payment_gateway TEXT
    payment_id TEXT · status TEXT · created_at TIMESTAMPTZ
    UNIQUE(payment_gateway, payment_id)  ← idempotency anchor

The new 6-tier pricing (Free / Starter / Basic / Standard / Pro / Business)
is upserted here. The old 7-tier plan rows are kept around so historical
``subscriptions.plan_id`` FKs stay valid, but ``active=FALSE`` hides them
from /api/billing/plans.

usage_tracking is intentionally NOT dropped — keeping it lets us preserve
analytics history. New queries no longer write to it.
"""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "016"
down_revision: Union[str, None] = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── subscriptions: add balance + history columns ──────────────────────
    op.add_column(
        "subscriptions",
        sa.Column("remaining_queries", sa.Integer(), server_default=sa.text("15"), nullable=False),
    )
    op.add_column(
        "subscriptions",
        sa.Column("total_queries_purchased", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "subscriptions",
        sa.Column("total_queries_used", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "subscriptions",
        sa.Column("last_paid_plan_id", sa.Text(), nullable=True),
    )

    # ── plans: query-pack columns ─────────────────────────────────────────
    op.add_column(
        "plans",
        sa.Column("queries_included", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "plans",
        sa.Column("is_one_time", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
    )

    # ── transactions table ────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id          UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            plan_id          TEXT NOT NULL REFERENCES plans(id),
            plan_name        TEXT NOT NULL,
            amount_paid      INTEGER NOT NULL,
            currency         TEXT NOT NULL,
            queries_added    INTEGER NOT NULL,
            payment_gateway  TEXT NOT NULL
                             CHECK (payment_gateway IN ('stripe', 'phonepe', 'gpay')),
            payment_id       TEXT NOT NULL,
            status           TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'success', 'failed', 'refunded')),
            error            TEXT,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT transactions_gateway_pid_uniq UNIQUE (payment_gateway, payment_id)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_user_id ON transactions(user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_status ON transactions(status)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_created_at ON transactions(created_at DESC)")

    # ── Seed the new 6-tier pricing ───────────────────────────────────────
    # 700 queries per $5 baseline. INR uses a fixed conversion (₹83/$).
    # Old "growth/scale/enterprise" rows stay in the table (active=FALSE) so
    # any historical subscription FK still resolves.
    # asyncpg rejects multi-statement op.execute(), so each is split out.
    op.execute(
        "UPDATE plans SET active = FALSE WHERE id IN ('growth', 'scale', 'enterprise')"
    )
    op.execute(
        """
        INSERT INTO plans (
            id, name, query_limit, document_limit, project_limit,
            max_file_size_mb, max_api_keys, max_scrape_pages,
            rate_limit_per_min, allow_streaming, allow_handoff, allow_export,
            allow_remove_branding, allow_custom_css, allow_url_scraping,
            allow_agentic, max_agentic_tools_per_project,
            max_agentic_calls_per_month, analytics_level, themes_available,
            support_level, price_usd_cents, price_inr_paise, sort_order,
            queries_included, is_one_time, active
        ) VALUES
        ('free',     'Free',       15,    3,   1,  1,  0,  0,   5,
            FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, 0, 0,
            'basic', 'limited', 'none',          0,      0,      0, 15,    TRUE, TRUE),
        ('starter',  'Starter',    700,   20,  3,  25, 1,  20,  20,
            TRUE,  FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, 0, 0,
            'basic', 'all',     'email',         500,    41500,  1, 700,   TRUE, TRUE),
        ('basic',    'Basic',      1400,  40,  5,  25, 2,  50,  30,
            TRUE,  TRUE,  FALSE, FALSE, FALSE, TRUE,  FALSE, 0, 0,
            'basic', 'all',     'email',         1000,   83000,  2, 1400,  TRUE, TRUE),
        ('standard', 'Standard',   2100,  80,  10, 50, 4,  100, 40,
            TRUE,  TRUE,  TRUE,  FALSE, FALSE, TRUE,  TRUE,  10, 1000,
            'full',  'all',     'email',         1500,   124500, 3, 2100,  TRUE, TRUE),
        ('pro',      'Pro',        3500,  150, 20, 100,10, 250, 60,
            TRUE,  TRUE,  TRUE,  TRUE,  FALSE, TRUE,  TRUE,  25, 5000,
            'full_export', 'all', 'priority_email', 2500, 207500, 4, 3500,  TRUE, TRUE),
        ('business', 'Business',   7000,  500, 50, 250,50, 1000,120,
            TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  TRUE,  100,20000,
            'full_export', 'all', 'slack',          5000, 415000, 5, 7000,  TRUE, TRUE)
        ON CONFLICT (id) DO UPDATE SET
            name = EXCLUDED.name,
            query_limit = EXCLUDED.query_limit,
            document_limit = EXCLUDED.document_limit,
            project_limit = EXCLUDED.project_limit,
            max_file_size_mb = EXCLUDED.max_file_size_mb,
            max_api_keys = EXCLUDED.max_api_keys,
            max_scrape_pages = EXCLUDED.max_scrape_pages,
            rate_limit_per_min = EXCLUDED.rate_limit_per_min,
            allow_streaming = EXCLUDED.allow_streaming,
            allow_handoff = EXCLUDED.allow_handoff,
            allow_export = EXCLUDED.allow_export,
            allow_remove_branding = EXCLUDED.allow_remove_branding,
            allow_custom_css = EXCLUDED.allow_custom_css,
            allow_url_scraping = EXCLUDED.allow_url_scraping,
            allow_agentic = EXCLUDED.allow_agentic,
            max_agentic_tools_per_project = EXCLUDED.max_agentic_tools_per_project,
            max_agentic_calls_per_month = EXCLUDED.max_agentic_calls_per_month,
            analytics_level = EXCLUDED.analytics_level,
            themes_available = EXCLUDED.themes_available,
            support_level = EXCLUDED.support_level,
            price_usd_cents = EXCLUDED.price_usd_cents,
            price_inr_paise = EXCLUDED.price_inr_paise,
            sort_order = EXCLUDED.sort_order,
            queries_included = EXCLUDED.queries_included,
            is_one_time = EXCLUDED.is_one_time,
            active = EXCLUDED.active;
        """
    )

    # Backfill existing free-plan users with 15 queries so they don't get
    # locked out on first deploy. Paid users keep whatever they already had
    # in the (now-removed) monthly tracker — they'll be on the new model
    # going forward.
    op.execute(
        """
        UPDATE subscriptions
            SET remaining_queries = 15
            WHERE plan_id = 'free' AND remaining_queries = 0;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS transactions")
    op.drop_column("plans", "is_one_time")
    op.drop_column("plans", "queries_included")
    op.drop_column("subscriptions", "last_paid_plan_id")
    op.drop_column("subscriptions", "total_queries_used")
    op.drop_column("subscriptions", "total_queries_purchased")
    op.drop_column("subscriptions", "remaining_queries")
