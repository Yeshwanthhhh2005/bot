"""Custom-plan negotiation tickets + per-user plan overrides + pay-as-you-go.

Adds:

* ``custom_plan_requests`` — negotiation tickets a customer raises ("I need
  100k queries", "pricing too high", "want pay-as-you-go", "other"). The admin
  reviews, responds, and applies real changes to the user's subscription.

* subscriptions override columns — let an admin grant a fully custom plan to a
  single user, reflected immediately in their account:
    is_unlimited              BOOL  — bypass the query quota entirely
    custom_plan               BOOL  — flag: this user is on an admin-set plan
    custom_monthly_inr_paise  INT   — custom price (display / future billing)
    custom_note               TEXT  — label shown to the user, e.g. "Custom: 100k/mo"

* subscriptions pay-as-you-go columns — prepaid wallet model (0.83 rupee/query
  default = 83 per 100). The user loads a balance via Razorpay; each query
  deducts the rate; when the balance can't cover one more query they're
  paywalled. Real money, no failed auto-charges.
    payg_enabled               BOOL
    payg_rate_paise_per_query  INT  DEFAULT 83
    payg_balance_paise         INT  DEFAULT 0   (prepaid wallet)
    payg_queries_used          INT  DEFAULT 0   (lifetime PAYG queries)
    payg_charged_paise         INT  DEFAULT 0   (lifetime PAYG spend)
"""
from __future__ import annotations

from typing import Union

from alembic import op

revision: str = "024"
down_revision: Union[str, None] = "023"
branch_labels = None
depends_on = None


_SUB_COLS = [
    "ADD COLUMN IF NOT EXISTS is_unlimited BOOLEAN NOT NULL DEFAULT FALSE",
    "ADD COLUMN IF NOT EXISTS custom_plan BOOLEAN NOT NULL DEFAULT FALSE",
    "ADD COLUMN IF NOT EXISTS custom_monthly_inr_paise INTEGER",
    "ADD COLUMN IF NOT EXISTS custom_note TEXT",
    "ADD COLUMN IF NOT EXISTS payg_enabled BOOLEAN NOT NULL DEFAULT FALSE",
    "ADD COLUMN IF NOT EXISTS payg_rate_paise_per_query INTEGER NOT NULL DEFAULT 83",
    "ADD COLUMN IF NOT EXISTS payg_balance_paise INTEGER NOT NULL DEFAULT 0",
    "ADD COLUMN IF NOT EXISTS payg_queries_used INTEGER NOT NULL DEFAULT 0",
    "ADD COLUMN IF NOT EXISTS payg_charged_paise INTEGER NOT NULL DEFAULT 0",
]


def upgrade() -> None:
    # ── negotiation tickets ────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS custom_plan_requests (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            request_type      TEXT NOT NULL
                              CHECK (request_type IN ('more_queries','cost_concern','pay_as_you_go','other')),
            message           TEXT NOT NULL,
            requested_queries INTEGER,
            status            TEXT NOT NULL DEFAULT 'pending'
                              CHECK (status IN ('pending','under_review','offer_made','accepted','rejected','closed')),
            admin_response    TEXT,
            admin_id          UUID,
            current_plan_id   TEXT,
            current_remaining INTEGER,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_custom_plan_requests_user ON custom_plan_requests(user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_custom_plan_requests_status ON custom_plan_requests(status)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_custom_plan_requests_created ON custom_plan_requests(created_at DESC)")

    # ── subscriptions: overrides + PAYG (one ALTER per column, asyncpg-safe) ─
    for clause in _SUB_COLS:
        op.execute(f"ALTER TABLE subscriptions {clause}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS custom_plan_requests")
    for col in [
        "is_unlimited", "custom_plan", "custom_monthly_inr_paise", "custom_note",
        "payg_enabled", "payg_rate_paise_per_query", "payg_balance_paise",
        "payg_queries_used", "payg_charged_paise",
    ]:
        op.execute(f"ALTER TABLE subscriptions DROP COLUMN IF EXISTS {col}")
