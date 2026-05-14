"""
One-time audit: list webhook_receiver tools that have no signing secret.

Run BEFORE deploying the hard-HMAC change. Output is JSON suitable for
piping into a customer-notification mail merge.

Usage:
    python -m scripts.audit_webhook_secrets

Exit codes:
    0 — no affected tools (safe to deploy without grace period)
    1 — one or more affected tools (run the grant_grace.sql snippet below)

Output:
    Prints JSON to stdout: list of {project_id, tool_id, name, created_at}.
    Logs human summary to stderr.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys


SQL = """
SELECT
    wt.id          AS tool_id,
    wt.project_id  AS project_id,
    wt.name        AS name,
    wt.created_at  AS created_at,
    p.name         AS project_name,
    p.user_id      AS owner_user_id
FROM workspace_tools wt
LEFT JOIN projects p ON p.id = wt.project_id
WHERE wt.kind = 'webhook_receiver'
  AND wt.enabled = TRUE
  AND (wt.spec ->> 'webhook_secret') IS NULL
ORDER BY wt.created_at DESC
"""


async def main() -> int:
    import asyncpg

    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("DATABASE_URL not set", file=sys.stderr)
        return 2

    conn = await asyncpg.connect(db_url)
    try:
        rows = await conn.fetch(SQL)
    finally:
        await conn.close()

    affected = [
        {
            "tool_id": str(r["tool_id"]),
            "project_id": str(r["project_id"]),
            "owner_user_id": str(r["owner_user_id"]) if r["owner_user_id"] else None,
            "tool_name": r["name"],
            "project_name": r["project_name"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]
    print(json.dumps(affected, indent=2))

    if not affected:
        print("\nOK — no webhook_receiver tools without secrets. Safe to deploy.", file=sys.stderr)
        return 0

    print(
        f"\nFound {len(affected)} webhook_receiver tool(s) without webhook_secret.\n"
        "These will start returning 401 after the HMAC-required change deploys.\n"
        "\nOptions:\n"
        "  1. Notify owners (use the JSON above) and give them 14 days to set\n"
        "     a webhook_secret in the dashboard. Then redeploy.\n"
        "  2. Grant a temporary grace period — run this in psql:\n\n"
        "        UPDATE workspace_tools SET spec = jsonb_set(\n"
        "            COALESCE(spec, '{}'::jsonb),\n"
        "            '{legacy_unsigned_grace_until}',\n"
        "            to_jsonb((now() + interval '14 days')::text)\n"
        "        )\n"
        "        WHERE kind='webhook_receiver'\n"
        "          AND (spec->>'webhook_secret') IS NULL;\n\n"
        "     Then in 14 days run this audit again — any tool still without\n"
        "     a secret will start 401-ing.\n",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
