"""Inspect chunks for NPT coverage."""
import asyncio, os, re
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
import asyncpg

async def main():
    url = os.getenv("DATABASE_URL", "").replace("channel_binding=require", "channel_binding=disable")
    conn = await asyncpg.connect(url, ssl="require", timeout=30)
    try:
        docs = await conn.fetch("SELECT id, filename, status FROM documents")
        print(f"--- {len(docs)} document(s) ---")
        for d in docs:
            print(f"  {d['id']}  {d['filename']}  status={d['status']}")
        print()

        for d in docs:
            rows = await conn.fetch(
                "SELECT chunk_index, length(text) AS n, (embedding IS NOT NULL) AS embedded, text "
                "FROM chunks WHERE document_id = $1 ORDER BY chunk_index",
                d["id"],
            )
            print(f"--- {d['filename']}: {len(rows)} chunks ---")
            total_chars = 0
            embedded_count = 0
            npt_seen = set()
            for r in rows:
                total_chars += r["n"]
                if r["embedded"]:
                    embedded_count += 1
                # Find every "NPT NN" reference in this chunk
                for m in re.findall(r"NPT[\s\-]?(\d+)", r["text"], flags=re.IGNORECASE):
                    npt_seen.add(int(m))
            print(f"  total chars: {total_chars}, embedded: {embedded_count}/{len(rows)}")
            print(f"  NPT numbers found in text: {sorted(npt_seen)}")
            # Show NPTs missing from 1..20
            missing = [n for n in range(1, 21) if n not in npt_seen]
            if missing:
                print(f"  MISSING from 1..20: {missing}")
            else:
                print(f"  All NPTs 1..20 present in chunks.")
            # Show last chunk so we can see whether the document was fully parsed
            if rows:
                last = rows[-1]
                tail = last["text"][-400:]
                print(f"  --- last chunk preview (chunk_index={last['chunk_index']}) ---")
                print("    " + tail.replace("\n", "\n    "))
    finally:
        await conn.close()

asyncio.run(main())
