"""One-shot: TRUNCATE all data in Neon, keep schema + seeded plans."""
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

import asyncpg


KEEP = {"plans"}


async def main():
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        print("DATABASE_URL not set", file=sys.stderr)
        sys.exit(1)
    url = raw.replace("channel_binding=require", "channel_binding=disable")

    conn = None
    for attempt in range(5):
        try:
            conn = await asyncpg.connect(url, ssl="require", timeout=30)
            break
        except Exception as e:
            print(f"connect attempt {attempt + 1} failed: {e}")
            await asyncio.sleep(3)
    if conn is None:
        print("Could not connect to Neon", file=sys.stderr)
        sys.exit(1)
    try:
        rows = await conn.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
        )
        all_tables = [r["tablename"] for r in rows]
        targets = [t for t in all_tables if t not in KEEP]
        print(f"Found {len(all_tables)} tables in public; truncating {len(targets)} (keeping {sorted(KEEP)}).")

        if not targets:
            print("Nothing to truncate.")
            return

        quoted = ", ".join(f'"{t}"' for t in targets)
        await conn.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE")
        print("TRUNCATE OK")

        # Re-seed default project (required by widget / single-tenant fallback)
        await conn.execute(
            """INSERT INTO projects (id, name)
               VALUES ('00000000-0000-0000-0000-000000000001'::UUID, 'Default Project')
               ON CONFLICT (id) DO NOTHING"""
        )
        print("Re-seeded default project.")

        for t in targets:
            n = await conn.fetchval(f'SELECT count(*) FROM "{t}"')
            if n:
                print(f"  {t}: {n} rows")
        print("Done.")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
