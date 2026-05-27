"""
Groundedness + relevance critic for RAG answers.

Extracted from ``server.channels.self_healing_rag`` so the streaming widget
pipeline (which never runs the full LangGraph cycle) can still benefit from
the quality guardrail. Design goals:

  * **Cost-bounded.** A claim-overlap heuristic decides PASS/FAIL on the
    clear-cut cases (~80% of queries empirically). Only the ambiguous middle
    band falls through to an LLM critic call.
  * **Fast-path for declines.** When the LLM correctly answers "I don't
    know", we PASS without any further checks — declining is grounded by
    definition and burning another LLM call to confirm is waste.
  * **Sub-100ms** for the typical PASS path.

Callers pass the user's question, retrieved chunks, the assistant's answer,
and the retrieval max similarity. They get back a verdict + reason. They
decide what to do with a FAIL (retry, fallback, warn the user, etc.).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Optional

from openai import AsyncOpenAI

from server.config import get_settings

logger = logging.getLogger(__name__)


CRITIC_MODEL = "gpt-4o-mini"

# Tunable thresholds. Calibrated empirically against text-embedding-3-small
# + gpt-4o-mini generations on NPT-style content.
_OVERLAP_PASS_THRESHOLD = 0.5    # ≥ this → heuristic PASS, skip LLM
_OVERLAP_FAIL_THRESHOLD = 0.15   # < this → heuristic FAIL, skip LLM
_MIN_SIM_FOR_HEURISTIC_PASS = 0.25  # require minimum retrieval quality alongside high overlap


_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "did",
    "for", "from", "had", "has", "have", "i", "if", "in", "is", "it", "its",
    "me", "my", "of", "on", "or", "our", "the", "to", "we", "what", "when",
    "where", "which", "who", "why", "with", "you", "your", "this", "that",
    "these", "those", "how", "can", "could", "would", "should", "will",
    "about", "into", "out", "up", "down", "us", "they", "them", "their",
    "not", "but", "so", "also", "more", "than", "then", "there", "here",
    "any", "all", "some", "no", "yes",
})


# Phrases that mean the model correctly said "I don't know" — declined
# rather than hallucinating, which is the desired behaviour. Auto-PASS.
_DECLINED_PHRASES: tuple[str, ...] = (
    "i don't have that information",
    "i don't have that",
    "i don't know",
    "i'm not sure",
    "not covered in",
    "no information about",
    "not available in",
    "couldn't find",
    "i don't have enough information",
    "i'm here to help with questions related to",
)


CRITIC_SYSTEM_PROMPT = (
    "You are a strict grounding auditor for a retrieval-augmented assistant.\n\n"
    "You will see the user's QUESTION, the assistant's ANSWER, and a summary of "
    "how well the answer's tokens align with the retrieved chunks. Apply BOTH:\n\n"
    "CHECK 1 — Groundedness: every factual claim (numbers, dates, names, "
    "policies, identifiers) must be supported by the chunks. Generic filler is "
    "allowed. An honest 'I don't know' is grounded by definition — PASS.\n\n"
    "CHECK 2 — Relevance: the answer must actually address the question. "
    "Off-topic answers FAIL even if grounded.\n\n"
    'Reply with strict JSON (no markdown): {"verdict": "PASS"|"FAIL", "reason": "<one short sentence>"}'
)


@dataclass
class CriticResult:
    """Outcome of a critic run. ``used_llm`` lets callers track cost."""
    verdict: str          # "PASS" | "FAIL"
    reason: str
    overlap: float        # 0.0..1.0
    used_llm: bool        # True only when the LLM critic was actually called


def _tokenize(text: str) -> set[str]:
    return {
        t for t in re.findall(r"[a-z0-9]{3,}", (text or "").lower())
        if t not in _STOPWORDS
    }


def _claim_overlap(answer: str, chunks: list[str]) -> tuple[float, set[str]]:
    """Return (overlap_ratio, unsupported_tokens).

    overlap_ratio = |answer_tokens ∩ chunks_tokens| / |answer_tokens|
    """
    a = _tokenize(answer)
    if not a:
        return 1.0, set()
    c: set[str] = set()
    for ch in chunks or []:
        c |= _tokenize(ch)
    supported = a & c
    unsupported = a - c
    return len(supported) / max(len(a), 1), unsupported


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _safe_json(raw: str) -> dict:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        m = _JSON_BLOCK_RE.search(raw)
        if not m:
            return {}
        try:
            return json.loads(m.group(0))
        except Exception:
            return {}


async def critique(
    *,
    question: str,
    answer: str,
    chunks: list[str],
    max_similarity: Optional[float] = None,
) -> CriticResult:
    """Audit a RAG answer for groundedness + relevance.

    Decision tree:

    1. Empty answer → FAIL (no LLM call).
    2. Answer contains a declined-phrase → PASS (no LLM call).
    3. No chunks retrieved + non-declined answer → FAIL (no LLM call).
    4. Overlap ≥ 0.5 AND max_sim ≥ 0.25 → PASS (no LLM call).
    5. Overlap < 0.15 → FAIL (no LLM call).
    6. Middle band → defer to LLM critic with tokenised summary (~80%
       fewer input tokens than passing chunks verbatim).
    """
    if not answer or not answer.strip():
        return CriticResult("FAIL", "Empty answer from generator.", 0.0, used_llm=False)

    answer_lower = answer.lower()
    if any(p in answer_lower for p in _DECLINED_PHRASES):
        return CriticResult("PASS", "Generator correctly declined.", 1.0, used_llm=False)

    if not chunks:
        return CriticResult(
            "FAIL", "Answer makes claims with no retrieved chunks.", 0.0, used_llm=False
        )

    overlap, unsupported = _claim_overlap(answer, chunks)

    # Heuristic PASS: high overlap and decent retrieval similarity.
    if (
        overlap >= _OVERLAP_PASS_THRESHOLD
        and (max_similarity is None or max_similarity >= _MIN_SIM_FOR_HEURISTIC_PASS)
    ):
        return CriticResult(
            "PASS", f"Heuristic PASS (overlap={overlap:.2f}).", overlap, used_llm=False
        )

    # Heuristic FAIL: very low overlap — answer is almost certainly inventing.
    if overlap < _OVERLAP_FAIL_THRESHOLD:
        return CriticResult(
            "FAIL",
            f"Heuristic FAIL (overlap={overlap:.2f}) — answer not grounded in chunks.",
            overlap,
            used_llm=False,
        )

    # Ambiguous band — call the LLM critic with a compact tokenised summary
    # instead of full chunks (~80% input-token savings).
    settings = get_settings()
    if not settings.openai_api_key:
        # No API key available — fall back to a permissive PASS so we don't
        # block answers on critic infrastructure failure.
        return CriticResult(
            "PASS",
            f"Critic unavailable; permissive pass (overlap={overlap:.2f}).",
            overlap, used_llm=False,
        )

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    unsupported_list = ", ".join(sorted(unsupported)[:30]) or "(none)"
    sim_hint = (
        f" Retrieval max-similarity was {max_similarity:.2f}."
        if max_similarity is not None else ""
    )
    user_block = (
        f"QUESTION:\n{question}\n\n"
        f"ANSWER:\n{answer}\n\n"
        "GROUNDING SUMMARY:\n"
        f"- Token-overlap with chunks: {overlap:.2f}\n"
        f"- Answer tokens NOT found in any chunk: {unsupported_list}\n"
        f"- Chunks retrieved: {len(chunks)}.{sim_hint}\n\n"
        "Decide PASS or FAIL based on whether the unsupported tokens look like "
        "material factual claims (numbers, names, dates, policies) or just "
        "connective language."
    )

    try:
        resp = await client.chat.completions.create(
            model=CRITIC_MODEL,
            messages=[
                {"role": "system", "content": CRITIC_SYSTEM_PROMPT},
                {"role": "user", "content": user_block},
            ],
            max_tokens=120,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        raw = (resp.choices[0].message.content or "").strip()
        parsed = _safe_json(raw)
        verdict = (parsed.get("verdict") or "").upper()
        reason = parsed.get("reason") or ""
        if verdict not in {"PASS", "FAIL"}:
            verdict = "FAIL"
            reason = reason or f"Unparseable critic verdict: {raw[:120]}"
    except Exception as exc:
        logger.warning("critique: LLM critic call failed: %s", exc, exc_info=True)
        # On infrastructure error, prefer the heuristic — already in the
        # ambiguous band, so default to PASS rather than blocking the answer.
        return CriticResult(
            "PASS",
            f"Critic LLM failed; heuristic-only pass (overlap={overlap:.2f}).",
            overlap, used_llm=False,
        )

    return CriticResult(verdict, reason, overlap, used_llm=True)
