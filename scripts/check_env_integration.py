"""
Verify Neon DB and OpenAI integration. Run from project root: python scripts/check_env_integration.py
Uses .env only; never prints secrets.
"""
from __future__ import annotations

import asyncio
import os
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


async def check_db() -> tuple[bool, str]:
    from server.database import init_db, close_db, get_pool

    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return False, "DATABASE_URL not set"
    try:
        pool = await init_db()
        if pool is None:
            return False, "init_db returned None"
        async with (await pool.acquire()) as conn:
            one = await conn.fetchval("SELECT 1")
            if one != 1:
                return False, "SELECT 1 failed"
            count = await conn.fetchval("SELECT count(*) FROM projects")
        await close_db()
        return True, f"Connected, {count} project(s)"
    except Exception as e:
        return False, str(e)


def check_openai_config() -> tuple[bool, str]:
    from server.config import get_settings

    s = get_settings()
    key = (getattr(s, "openai_api_key", "") or "").strip()
    if not key:
        return False, "OPENAI_API_KEY not set"
    return True, "OPENAI_API_KEY is set (length %d)" % len(key)


def check_openai_embedding() -> tuple[bool, str]:
    """Call OpenAI embeddings API once with a single word to verify the key works."""
    from server.embedding import get_embeddings_batch, EMBEDDING_DIM

    try:
        vectors = get_embeddings_batch(["hello"])
        if not vectors or len(vectors) != 1:
            return False, "Embedding returned no vector"
        v = vectors[0]
        if len(v) != EMBEDDING_DIM:
            return False, "Wrong dimension: %d (expected %d)" % (len(v), EMBEDDING_DIM)
        # Real embeddings are not all zeros
        if all(x == 0 for x in v):
            return False, "Got zero vector (key may be invalid or mock)"
        return True, "Embedding OK (dim=%d)" % len(v)
    except Exception as e:
        return False, str(e)


def check_openai_chat() -> tuple[bool, str]:
    """Call OpenAI chat (GPT-4o) once with a minimal prompt to verify the key works."""
    from server.config import get_settings

    try:
        from openai import OpenAI
        s = get_settings()
        client = OpenAI(api_key=s.openai_api_key or None)
        r = client.chat.completions.create(
            model=getattr(s, "chat_model", "gpt-4o") or "gpt-4o",
            messages=[{"role": "user", "content": "Say only: OK"}],
            max_tokens=10,
        )
        if not r.choices:
            return False, "No response from GPT"
        text = (r.choices[0].message.content or "").strip()
        return True, "GPT-4o OK (response: %s)" % (text[:50] if text else "empty")
    except Exception as e:
        return False, str(e)


async def main() -> None:
    print("=== Environment integration check ===\n")

    # 1. Database
    print("1. Neon database (DATABASE_URL)")
    ok, msg = await check_db()
    print("   %s  %s\n" % ("OK" if ok else "FAIL", msg))

    # 2. OpenAI config (no network)
    print("2. OpenAI config (OPENAI_API_KEY)")
    ok, msg = check_openai_config()
    print("   %s  %s\n" % ("OK" if ok else "FAIL", msg))

    if not ok:
        print("   Skipping embedding/chat tests (set OPENAI_API_KEY first).\n")
        return

    # 3. OpenAI embeddings (network call)
    print("3. OpenAI embeddings (text-embedding-3-small)")
    ok, msg = check_openai_embedding()
    print("   %s  %s\n" % ("OK" if ok else "FAIL", msg))

    # 4. OpenAI chat (network call)
    print("4. OpenAI chat (GPT-4o)")
    ok, msg = check_openai_chat()
    print("   %s  %s\n" % ("OK" if ok else "FAIL", msg))

    print("=== Done ===")


if __name__ == "__main__":
    asyncio.run(main())
