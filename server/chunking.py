"""
Split extracted text into chunks for embedding (Phase 2).

Defaults target the RAG retrieval sweet spot: small enough chunks that the
LLM context stays cheap, large enough that a single chunk usually carries
the full answer to a focused question.

* CHUNK_SIZE_TOKENS = 200  (~800 chars at 4 chars/token)
* OVERLAP_TOKENS    = 60   (30% overlap — preserves boundary context)
* MIN_CHUNK_TOKENS  = 30   (~120 chars — skip tiny fragments)

The chunker is also **identifier-aware**: documents structured as numbered
user stories (e.g. ``NPT-001``, ``NPT-020``…) are split at each marker so
every story becomes its own chunk. This matters for retrieval — a question
like "What does NPT-019 do?" should hit one focused chunk, not a 2,000-char
slab that bleeds into NPT-020.
"""
from __future__ import annotations

import re

# Approximate: 1 token ~ 4 characters for English
CHARS_PER_TOKEN = 4
CHUNK_SIZE_TOKENS = 200    # ~800 chars — middle of the 150–300 retrieval sweet spot
OVERLAP_TOKENS    = 60     # 30% overlap — small enough to keep dedup cost low
MIN_CHUNK_TOKENS  = 30     # ~120 chars — skip tiny fragments

CHUNK_SIZE_CHARS = CHUNK_SIZE_TOKENS * CHARS_PER_TOKEN
OVERLAP_CHARS    = OVERLAP_TOKENS    * CHARS_PER_TOKEN
MIN_CHUNK_CHARS  = MIN_CHUNK_TOKENS  * CHARS_PER_TOKEN

# Cap any single chunk emitted by the identifier-aware path. Long user
# stories get split further by the generic chunker, so this ceiling only
# affects pathological inputs (e.g. a single 10 KB NPT story).
MAX_IDENTIFIER_CHUNK_CHARS = CHUNK_SIZE_CHARS * 2  # 1600 chars

# Identifier-aware splitting. Matches uppercase-prefixed numbered IDs that
# are common in user-story / requirements documents:
#   NPT-001, NPT-020, EPIC-12, STORY-7, US-45, REQ-3
# Requires the marker to start a line OR follow whitespace so we don't
# false-split on identifiers embedded inside prose.
_IDENTIFIER_RE = re.compile(
    r"(?:^|(?<=\n))\s*([A-Z]{2,8}-\d{1,5})\b",
    re.MULTILINE,
)
# Detect enough markers to justify identifier-mode (avoid false-positives on
# a single stray ID in prose).
_MIN_IDENTIFIER_HITS_FOR_MODE = 3


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks.

    Strategy:

    1. **Identifier-aware split.** If the document is dense with user-story
       markers (``NPT-001`` etc.), split at each marker so every story
       becomes its own chunk. Stories larger than ``MAX_IDENTIFIER_CHUNK_CHARS``
       fall through to the generic splitter.
    2. **Generic split** (or fallback for non-structured docs): split on
       paragraph boundaries, then sentence boundaries for paragraphs longer
       than ``CHUNK_SIZE_CHARS``, with a small character-window overlap.

    Tiny chunks below ``MIN_CHUNK_CHARS`` are dropped.
    """
    if not (text and text.strip()):
        return []

    text = text.strip()

    # ── Identifier-aware path (user-story documents) ──────────────────────
    matches = list(_IDENTIFIER_RE.finditer(text))
    if len(matches) >= _MIN_IDENTIFIER_HITS_FOR_MODE:
        chunks: list[str] = []
        for i, m in enumerate(matches):
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            story = text[start:end].strip()
            if not story:
                continue
            if len(story) >= MIN_CHUNK_CHARS and len(story) <= MAX_IDENTIFIER_CHUNK_CHARS:
                chunks.append(story)
            elif len(story) > MAX_IDENTIFIER_CHUNK_CHARS:
                # Outsized story — fall back to generic chunker for this
                # one story so we still get sensible sub-chunks instead of
                # one 5KB blob the LLM can't fit alongside the prompt.
                chunks.extend(_chunk_generic(story))
            # else: too small, drop
        # If the identifier path produced anything usable, return it.
        # Otherwise fall through to the generic splitter rather than
        # silently dropping content.
        if chunks:
            return chunks

    # ── Generic path ──────────────────────────────────────────────────────
    return _chunk_generic(text)


def _chunk_generic(text: str) -> list[str]:
    """Paragraph-first generic chunker. Same algorithm as the pre-NPT
    implementation but tuned to the new 200-token target."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= CHUNK_SIZE_CHARS:
        return [text]

    chunks: list[str] = []
    paragraphs = re.split(r"\n\s*\n", text)
    current: list[str] = []
    current_len = 0

    def _flush(current: list[str]) -> tuple[list[str], int]:
        chunk = "\n\n".join(current)
        if len(chunk) >= MIN_CHUNK_CHARS:
            chunks.append(chunk)
        overlap_text = chunk[-OVERLAP_CHARS:] if len(chunk) > OVERLAP_CHARS else chunk
        space_idx = overlap_text.find(" ")
        if space_idx > 0:
            overlap_text = overlap_text[space_idx:].strip()
        if not overlap_text.strip():
            return [], 0
        return [overlap_text], len(overlap_text)

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if current_len + len(para) + 2 <= CHUNK_SIZE_CHARS:
            current.append(para)
            current_len += len(para) + 2
            continue
        if current:
            current, current_len = _flush(current)
        if len(para) > CHUNK_SIZE_CHARS:
            for part in _split_long_paragraph(para):
                if current_len + len(part) + 2 <= CHUNK_SIZE_CHARS:
                    current.append(part)
                    current_len += len(part) + 2
                else:
                    if current:
                        current, current_len = _flush(current)
                    current.append(part)
                    current_len = len(part) + 2
        else:
            current.append(para)
            current_len += len(para) + 2

    if current:
        chunk = "\n\n".join(current)
        if len(chunk) >= MIN_CHUNK_CHARS:
            chunks.append(chunk)

    return chunks


def _split_long_paragraph(para: str) -> list[str]:
    """Split a long paragraph into sentence-bounded pieces."""
    sentences = re.split(r"(?<![A-Z][a-z])(?<![A-Z])(?<=[.!?])\s+", para)
    parts: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if buf_len + len(s) + 1 <= CHUNK_SIZE_CHARS:
            buf.append(s)
            buf_len += len(s) + 1
            continue
        if buf:
            parts.append(" ".join(buf))
            overlap = buf[-1][-OVERLAP_CHARS:] if len(buf[-1]) > OVERLAP_CHARS else buf[-1]
            buf = [overlap] if overlap.strip() else []
            buf_len = len(overlap)
        if len(s) > CHUNK_SIZE_CHARS:
            for i in range(0, len(s), CHUNK_SIZE_CHARS - OVERLAP_CHARS):
                piece = s[i: i + CHUNK_SIZE_CHARS]
                if len(piece) >= MIN_CHUNK_CHARS:
                    parts.append(piece)
            buf = []
            buf_len = 0
        else:
            buf.append(s)
            buf_len = len(s) + 1

    if buf:
        part = " ".join(buf)
        if len(part) >= MIN_CHUNK_CHARS:
            parts.append(part)
    return parts
