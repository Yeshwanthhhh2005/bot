"""
History-aware query rewriting for multi-turn RAG retrieval.

A user follow-up like *"and what about the second one?"* has no standalone
retrieval signal — the embedding of those 7 words won't surface the right
chunks. This helper detects follow-up phrasing, then rewrites the question
into a standalone search query using the last few turns.

Extracted from ``server.channels.self_healing_rag`` so the streaming widget
pipeline (which doesn't run the LangGraph cycle) can use it too. The cost
is one cheap gpt-4o-mini call **only when the question looks like a
follow-up** — standalone questions skip the rewrite entirely.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from openai import AsyncOpenAI

from server.config import get_settings

logger = logging.getLogger(__name__)


REWRITE_MODEL = "gpt-4o-mini"


# Cheap follow-up heuristic — runs first so standalone questions pay zero
# tokens. Triggers a rewrite only when the question is short, contains a
# pronoun reference, or starts with a follow-up conjunction.
_PRONOUN_REFS: tuple[str, ...] = (
    " it ", " this ", " that ", " they ", " them ", " those ", " these ",
    " their ", " its ", " he ", " she ", " his ", " her ",
)
_FOLLOWUP_STARTS: tuple[str, ...] = (
    "and ", "but ", "or ", "also ", "what about", "how about", "why ",
    "and what", "what else", "anything else",
)

_REWRITE_SYSTEM_PROMPT = (
    "Rewrite the user's latest question as a STANDALONE search query. "
    "Resolve every pronoun and implicit reference using the conversation. "
    "Keep the user's intent and any specific terms; do not add new facts. "
    "If the question is already standalone, return it unchanged.\n"
    'Reply with strict JSON: {"query": "<rewritten question>"}'
)


def _looks_like_followup(question: str) -> bool:
    """Cheap detector — no LLM cost. Errs on the side of NOT triggering a
    rewrite for clearly standalone questions ("What is NPT-001?")."""
    if not question:
        return False
    q = question.strip()
    if not q:
        return False
    # Very short questions ("yes?", "more?", "the second one?") almost
    # always need history to be meaningful.
    if len(q.split()) <= 4:
        return True
    q_lower = " " + q.lower() + " "
    if any(ref in q_lower for ref in _PRONOUN_REFS):
        return True
    if q_lower.lstrip().startswith(_FOLLOWUP_STARTS):
        return True
    return False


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


async def rewrite_for_retrieval(question: str, history: Optional[list[dict]]) -> str:
    """Return a standalone retrieval query.

    Returns the original question unchanged when:
      - history is empty / None
      - the question doesn't look like a follow-up
      - the rewrite call fails (fail-open)

    Cost: zero tokens for standalone questions (the common case);
    ~150 tokens for genuine follow-ups.
    """
    if not history:
        return question
    if not _looks_like_followup(question):
        return question

    settings = get_settings()
    if not settings.openai_api_key:
        return question

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    # Only the last 2 turns (4 messages max) — older context rarely helps
    # with pronoun resolution and burns input tokens.
    recent = (history or [])[-4:]
    convo = "\n".join(
        f"{m.get('role', 'user')}: {m.get('content', '')}" for m in recent
    )

    try:
        resp = await client.chat.completions.create(
            model=REWRITE_MODEL,
            messages=[
                {"role": "system", "content": _REWRITE_SYSTEM_PROMPT},
                {"role": "user", "content": f"CONVERSATION:\n{convo}\n\nQUESTION: {question}"},
            ],
            max_tokens=120,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        parsed = _safe_json((resp.choices[0].message.content or "").strip())
        rewritten = (parsed.get("query") or "").strip()
        # Only swap if the rewriter produced something non-empty AND
        # different from the input — otherwise it's a no-op call.
        if rewritten and rewritten.lower() != question.strip().lower():
            logger.debug(
                "rewrite_for_retrieval: %r -> %r", question, rewritten
            )
            return rewritten
        return question
    except Exception:
        logger.warning("rewrite_for_retrieval: rewrite failed", exc_info=True)
        return question
