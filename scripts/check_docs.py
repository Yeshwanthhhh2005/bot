"""Inspect documents table state."""
import asyncio, os, sys
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
import asyncpg

async def main():
    url = os.getenv("DATABASE_URL", "").replace("channel_binding=require", "channel_binding=disable")
    conn = await asyncpg.connect(url, ssl="require", timeout=30)
    try:
        cols = await conn.fetch("SELECT column_name, data_type FROM information_schema.columns WHERE table_name='documents' ORDER BY ordinal_position")
        print("documents columns:")
        for c in cols:
            print(f"  {c['column_name']}: {c['data_type']}")
        print()
        rows = await conn.fetch("SELECT * FROM documents ORDER BY created_at DESC LIMIT 10")
        print(f"documents rows: {len(rows)}")
        for r in rows:
            print(dict(r))
        print()
        nchunks = await conn.fetchval("SELECT count(*) FROM chunks")
        print(f"chunks total: {nchunks}")
    finally:
        await conn.close()

asyncio.run(main())
