"""
Split extracted text into chunks for embedding (Phase 2).
Target: ~500 tokens per chunk, ~50 token overlap (using ~4 chars per token).
"""
from __future__ import annotations

import re

# Approximate: 1 token ~ 4 characters for English
CHARS_PER_TOKEN = 4
CHUNK_SIZE_TOKENS = 500   # ~2000 chars — good balance of context vs. specificity
OVERLAP_TOKENS    = 100   # 20% overlap — ensures cross-chunk context isn't lost
MIN_CHUNK_TOKENS  = 30    # ~120 chars — skip tiny fragments

CHUNK_SIZE_CHARS = CHUNK_SIZE_TOKENS * CHARS_PER_TOKEN
OVERLAP_CHARS    = OVERLAP_TOKENS    * CHARS_PER_TOKEN
MIN_CHUNK_CHARS  = MIN_CHUNK_TOKENS  * CHARS_PER_TOKEN


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks.
    Splits on paragraph boundaries first, then sentence boundaries for long paragraphs.
    Overlap is 20% of chunk size (100 tokens) for strong cross-chunk continuity.
    Tiny chunks below MIN_CHUNK_CHARS are dropped.
    """
    if not (text and text.strip()):
        return []

    text = text.strip()
    if len(text) <= CHUNK_SIZE_CHARS:
        return [text]  # Always return a complete document as one chunk

    chunks: list[str] = []
    paragraphs = re.split(r"\n\s*\n", text)
    current: list[str] = []
    current_len = 0

    def _flush(current: list[str]) -> tuple[list[str], int]:
        chunk = "\n\n".join(current)
        if len(chunk) >= MIN_CHUNK_CHARS:
            chunks.append(chunk)
        overlap_text = chunk[-OVERLAP_CHARS:] if len(chunk) > OVERLAP_CHARS else chunk
        # Try to start overlap on a word boundary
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
    # Handles common abbreviations to avoid false sentence splits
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
