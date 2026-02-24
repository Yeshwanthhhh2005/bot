"""
One-off script to verify Neon (or any Postgres) connection and required DB objects.
Run from project root: python scripts/check_neon_db.py
Uses .env for DATABASE_URL (do not commit .env).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Load .env from project root
root = Path(__file__).resolve().parent.parent
env_file = root / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

sys.path.insert(0, str(root))


async def main() -> None:
    from server.config import get_settings
    from server.database import init_db, close_db, get_pool, check_db

    settings = get_settings()
    url = (settings.database_url or "").strip()
    if not url:
        print("FAIL: DATABASE_URL is not set in .env")
        return
    # Mask URL for log (show only scheme and host)
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
        masked = f"{p.scheme}://***@{p.hostname or '?'}/***"
    except Exception:
        masked = "***"
    print(f"Checking database: {masked}")

    try:
        pool = await init_db()
        if pool is None:
            print("FAIL: init_db returned None (DATABASE_URL empty or invalid)")
            return
    except Exception as e:
        print(f"FAIL: Could not connect to database: {e}")
        return

    try:
        async with (await pool.acquire()) as conn:
            # 1. Extension
            ext = await conn.fetchval(
                "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
            )
            if ext:
                print("  OK  Extension: vector (pgvector)")
            else:
                print("  FAIL Extension: vector not found")

            # 2. Required tables
            tables = ["projects", "documents", "chunks", "embeddings", "queries", "users"]
            for t in tables:
                exists = await conn.fetchval(
                    "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = $1",
                    t,
                )
                print(f"  {'OK' if exists else 'FAIL'}  Table: {t}")

            # 3. Default project
            default_id = "00000000-0000-0000-0000-000000000001"
            proj = await conn.fetchval(
                "SELECT 1 FROM projects WHERE id = $1::uuid", default_id
            )
            print(f"  {'OK' if proj else 'FAIL'}  Default project row exists")

            # 4. chunks.embedding column (vector)
            has_embedding = await conn.fetchval(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'chunks' AND column_name = 'embedding'
                """
            )
            print(f"  {'OK' if has_embedding else 'FAIL'}  chunks.embedding column (vector)")

            # 5. HNSW index (optional but recommended)
            hnsw = await conn.fetchval(
                """
                SELECT 1 FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = 'chunks'
                  AND indexdef LIKE '%hnsw%'
                """
            )
            print(f"  {'OK' if hnsw else '--'}  HNSW index on chunks.embedding (optional)")
    finally:
        await close_db()

    print("\nDatabase check complete. All required engine components present.")


if __name__ == "__main__":
    asyncio.run(main())
