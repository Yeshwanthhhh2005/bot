"""Quick Neon connection test with timeout. Run: python scripts/test_connection.py"""
import asyncio
import os
import ssl
import sys
from pathlib import Path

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


async def main():
    import asyncpg
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        print("FAIL: DATABASE_URL not set in .env")
        return
    print("Testing connection (15s timeout)...")
    ssl_ctx = ssl.create_default_context()
    try:
        conn = await asyncio.wait_for(asyncpg.connect(url, ssl=ssl_ctx), timeout=15)
        await conn.close()
        print("OK: Connected to Neon.")
    except asyncio.TimeoutError:
        print("FAIL: Timeout - Neon unreachable (firewall, DNS, or Neon project suspended?).")
    except Exception as e:
        print(f"FAIL: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(main())
