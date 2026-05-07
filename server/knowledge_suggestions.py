"""
Self-improving knowledge base suggestion engine.

Analyses unanswered / low-confidence queries from the last 30 days,
clusters them by topic using keyword co-occurrence, then asks GPT to
draft an FAQ entry for each cluster that has enough volume.

Called on-demand via POST /api/projects/{id}/suggestions/generate.
"""
from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# Signals here mirror /api/analytics/unanswered — see analytics.py for rationale.
# 0.15 is the realistic floor for text-embedding-3-small; the recurring-weak
# branch handles the case where similarity hovers around 0.20 but the bot
# clearly isn't doing well across many attempts.
_LOW_CONFIDENCE_THRESHOLD = 0.15
_RECURRING_WEAK_THRESHOLD = 0.30
_RECURRING_MIN_OCCURRENCES = 3
_MIN_CLUSTER_SIZE = 3
_MAX_INPUT_QUESTIONS = 200

# Soft-fallback regex: catches both the configured fallback and the paraphrases
# the LLM tends to produce ("I'm not sure about that", "I don't have specific
# information…", etc.). A definite-gap signal — singleton drafts are allowed
# when this fires, since one explicit "I don't know" is enough to warrant a FAQ.
_SOFT_FALLBACK_REGEX = (
    r"(i (don'?t|do not) (have|know)|"
    r"i'?m (not sure|unsure)|"
    r"i (cannot|can'?t) (find|locate|answer)|"
    r"(don'?t|do not) have (enough )?information|"
    r"no information (on|about|available)|"
    r"not (covered|available|something i (know|can)))"
)

_STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "how", "what", "when", "where", "why",
    "do", "does", "did", "can", "could", "would", "should", "will", "i", "my",
    "me", "your", "you", "to", "in", "on", "at", "for", "of", "and", "or", "not",
    "it", "this", "that", "be", "have", "has", "had", "if", "by", "from", "as",
    "with", "get", "use", "also", "any", "all", "some", "more", "our", "their",
    "its", "just", "help", "need", "want", "please", "tell", "show", "find",
    "make", "let", "know", "try", "see", "go", "no", "yes", "we", "they", "he",
    "she", "us", "him", "her", "them", "into", "there", "here", "up", "out", "so",
    "but", "then", "than", "about", "new", "one", "two", "three", "per", "which",
}


async def generate_suggestions(pool, project_id: UUID) -> list[dict]:
    """
    Main entry point.  Returns a list of newly-created suggestion dicts.
    Idempotent: if a suggestion for the same topic already exists and is
    still pending/approved, it is skipped.

    Gap definition (must satisfy at least one):
      • The bot returned the project's configured fallback message.
      • Best similarity for that question fell below _LOW_CONFIDENCE_THRESHOLD.
      • The question recurred ≥3× with avg similarity < _RECURRING_WEAK_THRESHOLD.

    Questions are deduplicated by normalized text so a single recurring gap
    feeds the clusterer once (with weight from `times_asked`) instead of
    flooding it with N copies.
    """
    # Resolve project's fallback string so we can detect when the bot fell back.
    from server.config import get_settings
    settings = get_settings()
    fallback_text: str = settings.rag_fallback_answer
    try:
        async with pool.acquire() as conn:
            cfg_row = await conn.fetchrow(
                "SELECT chatbot_config FROM projects WHERE id = $1", project_id
            )
        if cfg_row and cfg_row["chatbot_config"]:
            raw = cfg_row["chatbot_config"]
            cfg = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(cfg, dict) and cfg.get("fallback_answer"):
                fallback_text = str(cfg["fallback_answer"])
    except Exception:
        logger.exception("generate_suggestions: failed to load fallback_answer for %s", project_id)

    fallback_like = f"%{fallback_text[:60].strip().rstrip('.!?')}%"

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                (array_agg(question ORDER BY created_at DESC))[1] AS question,
                count(*) AS times_asked,
                (
                    bool_or(answer = $4 OR answer ILIKE $5)
                    OR bool_or(answer ~* $8)
                ) AS fallback_used
            FROM queries
            WHERE project_id = $1
              AND created_at > now() - INTERVAL '30 days'
              AND question IS NOT NULL
              AND btrim(question) <> ''
            GROUP BY lower(btrim(question))
            HAVING
                bool_or(answer = $4 OR answer ILIKE $5)
                OR bool_or(answer ~* $8)
                OR min(max_similarity) < $2
                OR (count(*) >= $6 AND avg(max_similarity) < $3)
            ORDER BY fallback_used DESC, times_asked DESC
            LIMIT $7
            """,
            project_id,
            _LOW_CONFIDENCE_THRESHOLD,
            _RECURRING_WEAK_THRESHOLD,
            fallback_text,
            fallback_like,
            _RECURRING_MIN_OCCURRENCES,
            _MAX_INPUT_QUESTIONS,
            _SOFT_FALLBACK_REGEX,
        )

    if not rows:
        logger.info("generate_suggestions: no gap questions for %s", project_id)
        return []

    # Split into definite-gap singletons (fallback was used) and clustering candidates.
    # Definite gaps always get a draft — one explicit "I don't know" is reason
    # enough to warrant a FAQ entry, even without volume.
    fallback_questions = [r["question"] for r in rows if r["fallback_used"]]
    cluster_candidates: list[str] = []
    for r in rows:
        if r["fallback_used"]:
            continue
        cluster_candidates.extend([r["question"]] * min(int(r["times_asked"]), 5))

    clusters: dict[str, list[str]] = {}
    # 1. Each definite-gap question becomes its own singleton cluster.
    for q in fallback_questions:
        clusters[q[:80]] = [q]
    # 2. Remaining candidates go through keyword clustering as before.
    if cluster_candidates:
        for label, qs in _cluster_by_keywords(cluster_candidates).items():
            if label in clusters:  # extremely unlikely collision
                clusters[label].extend(qs)
            else:
                clusters[label] = qs

    # Fetch existing pending/approved topics so we don't duplicate
    async with pool.acquire() as conn:
        existing = await conn.fetch(
            """SELECT topic FROM knowledge_suggestions
               WHERE project_id = $1 AND status IN ('pending', 'approved')""",
            project_id,
        )
    existing_topics = {r["topic"].lower() for r in existing}
    fallback_topic_set = {q[:80].lower() for q in fallback_questions}

    created: list[dict] = []
    for topic, cluster_qs in clusters.items():
        # Definite-gap singletons (the fallback path) bypass the volume threshold —
        # one explicit fallback is signal enough to draft an FAQ.
        is_definite_gap = topic.lower() in fallback_topic_set
        if not is_definite_gap and len(cluster_qs) < _MIN_CLUSTER_SIZE:
            continue
        if topic.lower() in existing_topics:
            continue

        draft = await _draft_faq(topic, cluster_qs[:10])
        if not draft:
            continue

        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    """INSERT INTO knowledge_suggestions
                           (project_id, topic, sample_questions, question_count,
                            suggested_title, suggested_content)
                       VALUES ($1, $2, $3, $4, $5, $6)
                       RETURNING id, topic, question_count, suggested_title""",
                    project_id,
                    topic,
                    cluster_qs[:5],
                    len(cluster_qs),
                    draft["title"],
                    draft["content"],
                )
            created.append({
                "id": str(row["id"]),
                "topic": row["topic"],
                "question_count": row["question_count"],
                "suggested_title": row["suggested_title"],
            })
            existing_topics.add(topic.lower())
        except Exception:
            logger.exception("generate_suggestions: DB insert failed for topic %r", topic)

    logger.info("generate_suggestions: created %d suggestions for project %s", len(created), project_id)
    return created


# ── Clustering ────────────────────────────────────────────────────────────────

def _cluster_by_keywords(questions: list[str]) -> dict[str, list[str]]:
    """
    Keyword co-occurrence clustering.  Extracts the 3 most informative words
    from each question, groups questions that share 2+ words.
    Returns {topic_label: [question, ...]}.
    """
    def _keywords(text: str) -> list[str]:
        words = [
            w.lower() for w in re.findall(r"\w+", text)
            if w.lower() not in _STOP_WORDS and len(w) > 2
        ]
        return words[:5]

    # Map question → keyword set
    q_kw: list[tuple[str, set[str]]] = [(q, set(_keywords(q))) for q in questions]

    clusters: dict[str, list[str]] = {}

    for q, kw in q_kw:
        if not kw:
            continue
        # Try to merge into an existing cluster
        merged = False
        for label in list(clusters.keys()):
            label_words = set(label.split())
            if len(kw & label_words) >= 2:
                clusters[label].append(q)
                merged = True
                break
        if not merged:
            # Create new cluster; label = top 3 keywords
            label = " ".join(sorted(kw)[:3])
            clusters[label] = [q]

    return clusters


# ── GPT draft ─────────────────────────────────────────────────────────────────

async def _draft_faq(topic: str, sample_questions: list[str]) -> Optional[dict]:
    """Ask GPT to write an FAQ entry that covers the given sample questions."""
    try:
        from openai import AsyncOpenAI
        from server.config import get_settings
        settings = get_settings()
        if not settings.openai_api_key:
            return None

        client = AsyncOpenAI(api_key=settings.openai_api_key)
        q_list = "\n".join(f"- {q}" for q in sample_questions)

        resp = await client.chat.completions.create(
            model=settings.chat_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a technical writer. Given a list of questions users are asking, "
                        "generate a clear and concise FAQ entry that would answer all of them. "
                        "Output JSON with exactly two string fields: 'title' (the FAQ heading, max 80 chars) "
                        "and 'content' (2-4 paragraphs of helpful, accurate information)."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Topic: {topic}\n\nUser questions:\n{q_list}\n\nGenerate the FAQ entry.",
                },
            ],
            max_tokens=800,
            temperature=0.3,
            response_format={"type": "json_object"},
        )
        raw = resp.choices[0].message.content or "{}"
        data = json.loads(raw)
        title = str(data.get("title", "")).strip()
        content = str(data.get("content", "")).strip()
        if title and content:
            return {"title": title, "content": content}
        return None
    except Exception:
        logger.exception("_draft_faq: GPT call failed for topic %r", topic)
        return None
