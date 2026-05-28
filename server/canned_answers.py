"""Canned-answer lookup — bypasses the LLM when the user's message matches
a Specific Question or a Quick Question that has a hardcoded answer.

Match strategy (waterfall — first hit wins):
  1. **Normalise** both sides — lowercase, strip outer whitespace, drop
     punctuation, normalise common contractions (i'm → i am, what's → what is).
  2. **Exact match** against the normalised question + every variant.
  3. **Substring containment**: stored question appears verbatim inside the
     user's longer query — catches "hey, am i good?" vs "am i good?".
  4. **Token superset**: every significant stored-question token is present
     in the user query — catches "so am i good or not?" vs "am i good".
  5. **Character-level similarity** (difflib SequenceMatcher ratio ≥ 0.78)
     — catches typos like "am i goood?" or "am i gud?".
  6. **Token-set Jaccard ≥ 0.75** — catches mild phrasing differences
     where the words overlap heavily.

Priority chain (called from ``server.channels.pipeline.process_query``):

  Specific Questions  →  Quick Questions with answer  →  LLM

The lookup is intentionally pure-Python and DB-only — no LLM call, no
embeddings — so it stays fast (< 5 ms typical) and free. Semantic
rephrasings with low token overlap ("do you think i'm good?" vs "am i
good?") still fall through to the LLM; embedding-based matching would
catch those at the cost of an extra OpenAI call per turn.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# Tokens shorter than 2 chars get dropped from the fuzzy Jaccard set so
# stopwords don't dominate the score.
_TOKEN_MIN_LEN = 2

# Lowered from 0.85 → 0.75 after spec required catching mild rephrasings.
# 0.7 was too permissive (false-fired "refund policy" → "privacy policy");
# 0.75 is the sweet spot in our manual test set.
_JACCARD_THRESHOLD = 0.75

# Character-similarity ratio for typo tolerance. 0.78 catches "goood",
# "gud", "goods", "Am I God" etc. without colliding on completely
# different questions of similar length.
_CHAR_RATIO_THRESHOLD = 0.78

# A token superset match (every stored token is present in the user query)
# is only a meaningful signal when the stored question has at least this
# many tokens — otherwise a 1-word stored question matches everything.
_MIN_TOKENS_FOR_SUPERSET = 2

# Common English contractions/synonyms that frequently differ between
# stored questions and user inputs. Applied during normalisation so
# "what's" and "what is" hash to the same string.
_CONTRACTIONS = [
    (r"\bwhat's\b",       "what is"),
    (r"\bwho's\b",        "who is"),
    (r"\bhow's\b",        "how is"),
    (r"\bwhere's\b",      "where is"),
    (r"\bwhen's\b",       "when is"),
    (r"\bthat's\b",       "that is"),
    (r"\bit's\b",         "it is"),
    (r"\bi'm\b",          "i am"),
    (r"\byou're\b",       "you are"),
    (r"\bthey're\b",      "they are"),
    (r"\bwe're\b",        "we are"),
    (r"\bdon't\b",        "do not"),
    (r"\bdoesn't\b",      "does not"),
    (r"\bdidn't\b",       "did not"),
    (r"\bcan't\b",        "cannot"),
    (r"\bwon't\b",        "will not"),
    (r"\bwouldn't\b",     "would not"),
    (r"\bisn't\b",        "is not"),
    (r"\baren't\b",       "are not"),
    (r"\bi've\b",         "i have"),
    (r"\byou've\b",       "you have"),
    (r"\bi'll\b",         "i will"),
    (r"\byou'll\b",       "you will"),
]


def _normalise(text: str) -> str:
    if not text:
        return ""
    s = text.strip().lower()
    # Expand contractions BEFORE stripping punctuation so the apostrophe
    # is still present for the regex to anchor on.
    for pat, repl in _CONTRACTIONS:
        s = re.sub(pat, repl, s)
    # Strip ALL punctuation (not just trailing) so "am i good!!" and
    # "am i, good?" both reduce to "am i good".
    s = re.sub(r"[^\w\s]+", " ", s)
    # Collapse whitespace.
    s = re.sub(r"\s+", " ", s).strip()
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
    """True if ``user_question`` matches the candidate or any variant.

    Six-layer waterfall — see module docstring for the full strategy.
    Returns on the first match; never runs LLM or embedding calls.
    """
    target_norm = _normalise(user_question)
    if not target_norm:
        return False
    target_tokens = _tokenise(user_question)

    candidates_norm = [_normalise(candidate_question)] + [
        _normalise(v) for v in (variants or [])
    ]
    candidates_norm = [c for c in candidates_norm if c]

    # Layer 1: exact match (normalised).
    if target_norm in candidates_norm:
        return True

    for c_norm in candidates_norm:
        # Layer 2: stored question appears verbatim inside the user query.
        # Bracket on word boundaries so "good" doesn't match "goodbye".
        # Cheap pre-check before the regex.
        if c_norm in target_norm:
            # Confirm word-boundary alignment so "am i good" inside
            # "am i goodbye" is rejected. Escape regex metas in c_norm.
            if re.search(rf"\b{re.escape(c_norm)}\b", target_norm):
                return True

        c_tokens = _tokenise(c_norm)

        # Layer 3: every significant stored-question token is in the
        # user query. Catches "hey, so am i good or not?" → "am i good?".
        if (
            len(c_tokens) >= _MIN_TOKENS_FOR_SUPERSET
            and c_tokens.issubset(target_tokens)
        ):
            return True

        # Layer 4: character-level similarity (typo tolerance).
        # SequenceMatcher.ratio() is O(n*m) but n,m are short user
        # questions; ~50 candidates per project keeps total well under 5 ms.
        if difflib.SequenceMatcher(None, target_norm, c_norm).ratio() >= _CHAR_RATIO_THRESHOLD:
            return True

        # Layer 5: token-set Jaccard. Catches phrasing differences where
        # most words overlap even if order or extras vary.
        if _jaccard(target_tokens, c_tokens) >= _JACCARD_THRESHOLD:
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
