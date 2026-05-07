"""Trace what PyMuPDF actually extracts from the PDF — block by block."""
import re, sys
from pathlib import Path

PDF = Path("uploads/1222422a-cf7b-4919-8da6-b3a17cd9411b/Requirement Document 1.pdf")
import fitz

doc = fitz.open(PDF)
print(f"PDF has {len(doc)} pages\n")

# Get full raw text from doc.get_text() (no filters)
raw_full = ""
for page in doc:
    raw_full += page.get_text() + "\n"

# Find every NPT mention in the RAW text
hits = list(re.finditer(r"NPT[^\n]{0,30}", raw_full))
print(f"--- {len(hits)} 'NPT' references in raw PDF text ---")
seen = set()
for h in hits:
    snippet = h.group(0).strip().replace("\n", " ")[:50]
    seen.add(snippet)
for s in sorted(seen):
    print(f"  {s!r}")

# Specifically check NPT 11 and 20
print("\n--- Looking for NPT 11 and NPT 20 ---")
for tok in ["NPT 11", "NPT11", "NPT-11", "NPT 20", "NPT20", "NPT-20"]:
    n = raw_full.count(tok)
    print(f"  {tok!r}: {n} occurrence(s)")

# Now run the same code path the server uses (parse_pdf with block sorting + filter)
print("\n--- Simulating server's parse_pdf to see what gets dropped ---")
dropped: list[tuple[int, str]] = []
kept_text: list[str] = []
for page_num, page in enumerate(doc):
    blocks = page.get_text("blocks")
    blocks.sort(key=lambda b: (round(b[1] / 20), b[0]))
    for b in blocks:
        line = b[4].strip()
        if not line:
            continue
        if len(line) <= 3 and re.fullmatch(r"[\d\W]+", line):
            dropped.append((page_num, line))
            continue
        kept_text.append(line)

print(f"Kept blocks: {len(kept_text)}, dropped: {len(dropped)}")
print(f"Dropped (page, text):")
for p, t in dropped[:50]:
    print(f"  page {p}: {t!r}")

# Find NPT mentions in the SERVER-PARSED output
server_text = "\n".join(kept_text)
print("\n--- NPT references in SERVER-PARSED text ---")
hits = sorted(set(m.group(0).strip().replace("\n", " ")[:50] for m in re.finditer(r"NPT[^\n]{0,30}", server_text)))
for s in hits:
    print(f"  {s!r}")

doc.close()
