"""Switch paid billing from one-time query packs to monthly subscriptions.

Product changes (see also server/routes/billing.py, server/usage.py):

* Free tier: 25 queries, **one-time** (no monthly reset). When depleted the
  user must subscribe. Bumped from 15 → 25.
* Paid tiers (Starter / Basic / Standard / Pro / Business): now **monthly
  recurring** subscriptions (``is_one_time = FALSE``). Quota RESETS to the
  tier amount on each renewal (use-it-or-lose-it — unused queries are NOT
  rolled over). New, larger query allowances:

      Starter   $5/mo    1,000
      Basic     $10/mo   2,500
      Standard  $20/mo   6,000
      Pro       $40/mo   15,000
      Business  $80/mo   40,000

  INR uses the fixed ₹83/$ conversion in ``price_inr_paise``.

* Top-up add-on: a new ``topup`` plan row (``is_addon = TRUE``) — $1 / ₹83 for
  100 extra queries. Paid subscribers only. Top-up queries live in the same
  ``remaining_queries`` balance and therefore **expire at the next renewal**
  (the reset SETs the balance to the plan amount). The frontend only offers
  the top-up when ≥5 days remain in the cycle and discloses the expiry.

Schema changes:
    plans          + is_addon BOOLEAN NOT NULL DEFAULT FALSE
    subscriptions  remaining_queries default 15 → 25 (new free signups)

The 6 existing tiers are updated in place (queries_included, query_limit,
price, is_one_time) via targeted UPDATEs so feature-flag columns are left
untouched. The ``topup`` row is upserted.

NOTE: existing users' balances are intentionally NOT modified — nobody loses
queries they already have. Paid users move onto the recurring model on their
next checkout; the webhook (invoice.paid) takes over quota resets from there.
"""
from __future__ import annotations

from typing import Union

from alembic import op

revision: str = "023"
down_revision: Union[str, None] = "022"
branch_labels = None
depends_on = None


# (id, queries_included, query_limit, price_usd_cents, price_inr_paise, is_one_time)
_TIERS = [
    ("free",      25,    25,    0,     0,      True),
    ("starter",   1000,  1000,  500,   41500,  False),
    ("basic",     2500,  2500,  1000,  83000,  False),
    ("standard",  6000,  6000,  2000,  166000, False),
    ("pro",       15000, 15000, 4000,  332000, False),
    ("business",  40000, 40000, 8000,  664000, False),
]


def upgrade() -> None:
    # ── plans: add-on flag (top-ups are not subscription tiers) ────────────
    op.execute(
        "ALTER TABLE plans ADD COLUMN IF NOT EXISTS is_addon BOOLEAN NOT NULL DEFAULT FALSE"
    )
    # Caches the Razorpay Plan id created (lazily) for each subscription tier
    # so we don't recreate it on every checkout.
    op.execute(
        "ALTER TABLE plans ADD COLUMN IF NOT EXISTS razorpay_plan_id TEXT"
    )

    # ── new free signups start with 25 (was 15) ────────────────────────────
    op.execute("ALTER TABLE subscriptions ALTER COLUMN remaining_queries SET DEFAULT 25")

    # ── subscriptions: track the Razorpay subscription id ──────────────────
    op.execute(
        "ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS razorpay_subscription_id TEXT"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_subscriptions_razorpay_sub_id "
        "ON subscriptions(razorpay_subscription_id)"
    )

    # ── transactions: allow gateway = 'razorpay' ───────────────────────────
    # Drop whatever CHECK currently constrains payment_gateway (the inline one
    # is auto-named), then re-add it including 'razorpay'.
    op.execute(
        """
        DO $$
        DECLARE c text;
        BEGIN
            FOR c IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'transactions'::regclass AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%payment_gateway%'
            LOOP
                EXECUTE 'ALTER TABLE transactions DROP CONSTRAINT ' || quote_ident(c);
            END LOOP;
        END $$;
        """
    )
    op.execute(
        "ALTER TABLE transactions ADD CONSTRAINT transactions_payment_gateway_check "
        "CHECK (payment_gateway IN ('stripe', 'phonepe', 'gpay', 'razorpay'))"
    )

    # ── re-price the 6 tiers in place (feature flags untouched) ─────────────
    # asyncpg rejects multi-statement op.execute(), so each runs on its own.
    for plan_id, queries, qlimit, usd, inr, one_time in _TIERS:
        op.execute(
            f"""
            UPDATE plans SET
                queries_included = {queries},
                query_limit      = {qlimit},
                price_usd_cents  = {usd},
                price_inr_paise  = {inr},
                is_one_time      = {'TRUE' if one_time else 'FALSE'},
                active           = TRUE,
                is_addon         = FALSE
            WHERE id = '{plan_id}'
            """
        )

    # ── top-up add-on SKU: $1 / ₹83 → 100 queries, paid users only ─────────
    # Only NOT NULL / referenced columns are supplied; feature flags default
    # to FALSE which is correct for an add-on (it grants queries, not features).
    op.execute(
        """
        INSERT INTO plans (
            id, name, query_limit, document_limit, project_limit,
            max_file_size_mb, max_api_keys, max_scrape_pages, rate_limit_per_min,
            analytics_level, themes_available, support_level,
            price_usd_cents, price_inr_paise, queries_included,
            is_one_time, active, sort_order, is_addon
        ) VALUES (
            'topup', 'Top-up (100 queries)', 100, 0, 0,
            0, 0, 0, 0,
            'basic', 'limited', 'none',
            100, 8300, 100,
            TRUE, TRUE, 99, TRUE
        )
        ON CONFLICT (id) DO UPDATE SET
            name             = EXCLUDED.name,
            queries_included = EXCLUDED.queries_included,
            query_limit      = EXCLUDED.query_limit,
            price_usd_cents  = EXCLUDED.price_usd_cents,
            price_inr_paise  = EXCLUDED.price_inr_paise,
            is_one_time      = EXCLUDED.is_one_time,
            active           = EXCLUDED.active,
            sort_order       = EXCLUDED.sort_order,
            is_addon         = EXCLUDED.is_addon
        """
    )


def downgrade() -> None:
    # Revert the 6 tiers to the migration-016 query-pack values.
    legacy = [
        ("free",      15,    15,    0,     0,      "TRUE"),
        ("starter",   700,   700,   500,   41500,  "TRUE"),
        ("basic",     1400,  1400,  1000,  83000,  "TRUE"),
        ("standard",  2100,  2100,  1500,  124500, "TRUE"),
        ("pro",       3500,  3500,  2500,  207500, "TRUE"),
        ("business",  7000,  7000,  5000,  415000, "TRUE"),
    ]
    for plan_id, queries, qlimit, usd, inr, one_time in legacy:
        op.execute(
            f"""
            UPDATE plans SET
                queries_included = {queries},
                query_limit      = {qlimit},
                price_usd_cents  = {usd},
                price_inr_paise  = {inr},
                is_one_time      = {one_time}
            WHERE id = '{plan_id}'
            """
        )
    op.execute("DELETE FROM plans WHERE id = 'topup'")
    op.execute("ALTER TABLE subscriptions ALTER COLUMN remaining_queries SET DEFAULT 15")
    op.execute("ALTER TABLE plans DROP COLUMN IF EXISTS is_addon")
    op.execute("ALTER TABLE plans DROP COLUMN IF EXISTS razorpay_plan_id")
    op.execute("ALTER TABLE subscriptions DROP COLUMN IF EXISTS razorpay_subscription_id")
    op.execute(
        "ALTER TABLE transactions DROP CONSTRAINT IF EXISTS transactions_payment_gateway_check"
    )
    op.execute(
        "ALTER TABLE transactions ADD CONSTRAINT transactions_payment_gateway_check "
        "CHECK (payment_gateway IN ('stripe', 'phonepe', 'gpay'))"
    )
