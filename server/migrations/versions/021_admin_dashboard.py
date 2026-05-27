"""Admin console: role + 2FA + audit log + platform settings + broadcasts.

Adds the columns and tables required by the standalone admin dashboard
(admin-client/) to operate against real data. Specifically:

* users
    + admin_role          TEXT NULL — one of
                          super_admin | support_admin | finance_admin | analytics_admin.
                          NULL means "not an admin".
    + admin_password_hash TEXT NULL — bcrypt hash. Independent of Supabase
                          password; lets admin login work on its own subdomain
                          without depending on the Supabase auth pipeline.
    + admin_totp_secret   TEXT NULL — base32 secret for TOTP. NULL when 2FA off.
    + admin_2fa_enabled   BOOLEAN NOT NULL DEFAULT FALSE
    + admin_last_login_at TIMESTAMPTZ NULL
    + status              TEXT NOT NULL DEFAULT 'active' — one of
                          active | suspended | churned. Admin actions can flip
                          this to gate access globally.

* admin_audit_log (NEW) — every admin action is recorded here. Append-only.

* platform_settings (NEW, singleton row id=1) — maintenance mode flag, banner
  config, JSONB feature flags.

* admin_broadcasts (NEW) — admin-composed broadcast notifications. Distinct
  from the per-user ``notifications`` table (which is the user dashboard
  bell). Audience is stored as JSONB so we can represent
  ``all|users|plan|activity|signup_range`` cheaply.
"""
from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "021"
down_revision: Union[str, None] = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── users: admin columns ──────────────────────────────────────────────
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_role TEXT NULL
                CHECK (admin_role IS NULL OR admin_role IN (
                    'super_admin', 'support_admin',
                    'finance_admin', 'analytics_admin'
                ));
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_password_hash TEXT NULL;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_totp_secret TEXT NULL;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_2fa_enabled BOOLEAN NOT NULL DEFAULT FALSE;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_last_login_at TIMESTAMPTZ NULL;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended', 'churned'));
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
            ALTER TABLE users ADD COLUMN admin_display_name TEXT NULL;
        EXCEPTION WHEN duplicate_column THEN NULL;
        END $$;
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_users_admin_role "
        "ON users(admin_role) WHERE admin_role IS NOT NULL"
    )

    # ── admin_audit_log ───────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_audit_log (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            admin_id     UUID NOT NULL REFERENCES users(id) ON DELETE SET NULL,
            admin_name   TEXT NOT NULL,
            admin_role   TEXT NOT NULL,
            action       TEXT NOT NULL,
            target_type  TEXT NOT NULL,
            target_id    TEXT NULL,
            target_label TEXT NULL,
            detail       TEXT NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_audit_created "
        "ON admin_audit_log(created_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_audit_admin "
        "ON admin_audit_log(admin_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_audit_target "
        "ON admin_audit_log(target_type, target_id)"
    )

    # ── platform_settings (singleton) ─────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_settings (
            id                    INT PRIMARY KEY DEFAULT 1,
            maintenance_enabled   BOOLEAN NOT NULL DEFAULT FALSE,
            maintenance_message   TEXT NOT NULL DEFAULT '',
            banner_enabled        BOOLEAN NOT NULL DEFAULT FALSE,
            banner_message        TEXT NOT NULL DEFAULT '',
            banner_severity       TEXT NOT NULL DEFAULT 'info'
                                   CHECK (banner_severity IN ('info','warning','critical')),
            feature_flags         JSONB NOT NULL DEFAULT '[]'::jsonb,
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (id = 1)
        )
        """
    )
    # Insert the singleton row; SQLAlchemy text() parsing trips over the
    # ``:true``/``:false`` substrings if we inline the JSON here, so the
    # default JSONB array gets seeded in two steps.
    op.execute("INSERT INTO platform_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
    op.execute(
        """
        UPDATE platform_settings
           SET feature_flags = jsonb_build_array(
                 jsonb_build_object('key','agentic_mode','label','Agentic Mode',
                                    'description','Tool-calling agentic chat loop',
                                    'enabled', TRUE, 'coming_soon', FALSE),
                 jsonb_build_object('key','agentic_handoff_email','label','Email handoff',
                                    'description','Bots can email a human teammate',
                                    'enabled', TRUE, 'coming_soon', FALSE),
                 jsonb_build_object('key','agentic_handoff_slack','label','Slack handoff',
                                    'description','Bots can post into a Slack channel',
                                    'enabled', TRUE, 'coming_soon', FALSE),
                 jsonb_build_object('key','voice_calls','label','Voice agent (beta)',
                                    'description','Inbound voice support for bots',
                                    'enabled', FALSE, 'coming_soon', TRUE),
                 jsonb_build_object('key','multi_lang_auto','label','Auto-translate',
                                    'description',
                                    concat('Translate responses to the visitor', chr(39), 's language'),
                                    'enabled', FALSE, 'coming_soon', TRUE),
                 jsonb_build_object('key','agentic_browse','label','Web browsing tool',
                                    'description','Let the bot fetch live web pages',
                                    'enabled', FALSE, 'coming_soon', TRUE)
               )
         WHERE id = 1
        """
    )

    # ── admin_broadcasts ──────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_broadcasts (
            id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            title            TEXT NOT NULL,
            message          TEXT NOT NULL,
            type             TEXT NOT NULL DEFAULT 'info'
                              CHECK (type IN ('info','warning','critical')),
            -- audience is JSONB with one of these shapes:
            --   {"kind":"all"}
            --   {"kind":"users", "user_ids":[...]}
            --   {"kind":"plan",  "plans":[...]}
            --   {"kind":"activity", "status":"active|suspended|churned"}
            --   {"kind":"signup_range", "from":"ISO", "to":"ISO"}
            audience         JSONB NOT NULL,
            scheduled_for    TIMESTAMPTZ NULL,
            sent_at          TIMESTAMPTZ NULL,
            delivery_status  TEXT NOT NULL DEFAULT 'draft'
                              CHECK (delivery_status IN
                                  ('draft','scheduled','sent','cancelled','failed')),
            recipient_count  INTEGER NOT NULL DEFAULT 0,
            created_by       UUID NULL REFERENCES users(id) ON DELETE SET NULL,
            created_by_name  TEXT NOT NULL,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_broadcasts_created "
        "ON admin_broadcasts(created_at DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_broadcasts_scheduled "
        "ON admin_broadcasts(scheduled_for) WHERE delivery_status = 'scheduled'"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS admin_broadcasts")
    op.execute("DROP TABLE IF EXISTS platform_settings")
    op.execute("DROP TABLE IF EXISTS admin_audit_log")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_display_name")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS status")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_last_login_at")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_2fa_enabled")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_totp_secret")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_password_hash")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS admin_role")
