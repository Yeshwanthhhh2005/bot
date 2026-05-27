"""Canned-answer lookup — bypasses the LLM when the user's message matches
a Specific Question or a Quick Question that has a hardcoded answer.

Match strategy:
  1. **Normalise** both sides — lowercase, strip outer whitespace, drop
     trailing punctuation, collapse internal whitespace.
  2. **Exact match** against the normalised question, plus every variant.
  3. **Fuzzy fallback**: if no exact hit, try token-set Jaccard similarity
     ≥ 0.85 against question + variants. Catches "what is your refund
     policy" vs "what's your refund policy".

Priority chain (called from ``server.channels.pipeline.process_query``):

  Specific Questions  →  Quick Questions with answer  →  LLM

The lookup is intentionally pure-Python and DB-only — no LLM call, no
embeddings — so it stays fast (< 5 ms typical) and free.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# Tokens shorter than 2 chars get dropped from the fuzzy Jaccard set so
# stopwords don't dominate the score.
_TOKEN_MIN_LEN = 2
_FUZZY_THRESHOLD = 0.85


def _normalise(text: str) -> str:
    if not text:
        return ""
    s = text.strip().lower()
    # Drop common end punctuation that doesn't change semantics.
    s = re.sub(r"[?!.,;:\"']+$", "", s)
    # Collapse whitespace.
    s = re.sub(r"\s+", " ", s)
    return s


def _tokenise(text: str) -> set[str]:
    norm = _normalise(text)
    return {t for t in re.findall(r"[a-z0-9]+", norm) if len(t) >= _TOKEN_MIN_LEN}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = a & b
    union = a | b
    return len(inter) / len(union)


def _matches(
    user_question: str,
    candidate_question: str,
    variants: list[str],
) -> bool:
    """True if ``user_question`` matches either the candidate or any variant.

    Exact-match (after normalisation) wins immediately; falls through to
    token-set Jaccard ≥ _FUZZY_THRESHOLD for "what's"/"what is" style
    variations the operator won't have written by hand.
    """
    target_norm = _normalise(user_question)
    if not target_norm:
        return False

    candidates_norm = [_normalise(candidate_question)] + [
        _normalise(v) for v in (variants or [])
    ]
    candidates_norm = [c for c in candidates_norm if c]

    if target_norm in candidates_norm:
        return True

    target_tokens = _tokenise(user_question)
    for c in candidates_norm:
        c_tokens = _tokenise(c)
        if _jaccard(target_tokens, c_tokens) >= _FUZZY_THRESHOLD:
            return True
    return False


async def lookup_specific_answer(
    pool, project_id: UUID, user_question: str,
) -> Optional[dict]:
    """Return ``{answer, source: 'specific', matched_id}`` or None.

    Reads every specific_questions row for the project and runs the matcher
    in-process. With MAX_VARIANTS=20 and typical N<50 per project this is
    well under 5 ms.
    """
    if not user_question or not user_question.strip():
        return None
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, question, variants, answer
                   FROM   specific_questions
                   WHERE  project_id = $1""",
                project_id,
            )
    except Exception:
        logger.exception("lookup_specific_answer: query failed project=%s", project_id)
        return None

    for r in rows:
        variants = r["variants"]
        if isinstance(variants, str):
            try:
                variants = json.loads(variants)
            except Exception:
                variants = []
        if _matches(user_question, r["question"] or "", list(variants or [])):
            return {
                "answer": r["answer"],
                "source": "specific",
                "matched_id": str(r["id"]),
                "matched_question": r["question"],
            }
    return None


def lookup_quick_question_answer(
    chatbot_config: dict, user_question: str,
) -> Optional[dict]:
    """Check the ``starter_questions`` array on chatbot_config for a hardcoded
    answer matching ``user_question``. Returns ``{answer, source, matched}``
    or None.

    Quick-Question matching is **exact only** (after normalisation) — fuzzy
    matching is reserved for the explicitly-curated Specific Questions
    section to avoid surprising the operator.
    """
    if not user_question or not user_question.strip():
        return None
    starters = (chatbot_config or {}).get("starter_questions") or []
    target_norm = _normalise(user_question)
    if not target_norm:
        return None
    for entry in starters:
        if isinstance(entry, str):
            # Legacy plain-string entry has no answer.
            continue
        if not isinstance(entry, dict):
            continue
        q = entry.get("question") or ""
        a = entry.get("answer")
        if not a or not isinstance(a, str) or not a.strip():
            continue
        if _normalise(q) == target_norm:
            return {
                "answer": a.strip(),
                "source": "quick",
                "matched": q,
            }
    return None
