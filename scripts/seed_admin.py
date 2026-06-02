"""Seed (or update) an admin user for the BotPlexus admin console.

Usage:
    python -m scripts.seed_admin <email> <password> [--role super_admin] [--name "Full Name"] [--enable-2fa]

The first admin must be created out-of-band (no /api/admin endpoint exists
to create the very first one — that would be a chicken-and-egg). After this
seed runs, subsequent admins can be created from the console UI.

This script:
  * Hashes the password with bcrypt.
  * Sets users.admin_role to the requested role (default super_admin).
  * If --enable-2fa is passed, generates a TOTP secret and prints both the
    base32 secret and the otpauth:// URI so you can scan it into an
    authenticator app.
  * Upserts: if the email already exists, the row is updated in place.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from server.admin_auth import (
    ALL_ROLES,
    generate_totp_secret,
    hash_password,
    totp_provisioning_uri,
)
from server.database import get_pool, init_db, close_db


async def _run(email: str, password: str, role: str, name: str | None, enable_2fa: bool) -> int:
    await init_db()
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            existing = await conn.fetchrow("SELECT id FROM users WHERE LOWER(email) = LOWER($1)", email)
            totp_secret = generate_totp_secret() if enable_2fa else None
            display_name = name or email.split("@", 1)[0].replace(".", " ").title()
            pw_hash = hash_password(password)
            if existing:
                await conn.execute(
                    """UPDATE users
                          SET admin_role          = $1,
                              admin_display_name  = $2,
                              admin_password_hash = $3,
                              admin_totp_secret   = COALESCE($4, admin_totp_secret),
                              admin_2fa_enabled   = $5
                        WHERE id = $6""",
                    role, display_name, pw_hash, totp_secret, enable_2fa, existing["id"],
                )
                print(f"[OK] Updated existing user {email} -> role {role}")
            else:
                await conn.execute(
                    """INSERT INTO users
                           (email, admin_role, admin_display_name,
                            admin_password_hash, admin_totp_secret, admin_2fa_enabled)
                       VALUES ($1, $2, $3, $4, $5, $6)""",
                    email, role, display_name, pw_hash, totp_secret, enable_2fa,
                )
                print(f"[OK] Created admin {email} -> role {role}")

            if enable_2fa and totp_secret:
                print()
                print("2FA enabled. Save this somewhere safe:")
                print(f"  Secret (base32) : {totp_secret}")
                print(f"  otpauth URI     : {totp_provisioning_uri(totp_secret, email)}")
                print()
                print("Scan the URI as a QR code in Google Authenticator / Authy / 1Password.")
        return 0
    finally:
        await close_db()


def main() -> None:
    ap = argparse.ArgumentParser(description="Seed/update an admin user for the BotPlexus admin console.")
    ap.add_argument("email")
    ap.add_argument("password")
    ap.add_argument("--role", choices=ALL_ROLES, default="super_admin")
    ap.add_argument("--name", default=None, help="Display name (defaults to email local-part)")
    ap.add_argument("--enable-2fa", action="store_true", help="Generate a TOTP secret and require 2FA on login")
    args = ap.parse_args()

    rc = asyncio.run(_run(args.email, args.password, args.role, args.name, args.enable_2fa))
    sys.exit(rc)


if __name__ == "__main__":
    main()
