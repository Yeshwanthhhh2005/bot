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

_LOW_CONFIDENCE_THRESHOLD = 0.3
_MIN_CLUSTER_SIZE = 3
_MAX_INPUT_QUESTIONS = 200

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
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT question FROM queries
               WHERE project_id = $1
                 AND (max_similarity IS NULL OR max_similarity < $2)
                 AND created_at > now() - INTERVAL '30 days'
               ORDER BY created_at DESC
               LIMIT $3""",
            project_id, _LOW_CONFIDENCE_THRESHOLD, _MAX_INPUT_QUESTIONS,
        )

    if len(rows) < _MIN_CLUSTER_SIZE:
        logger.info("generate_suggestions: not enough low-confidence queries for %s (%d)", project_id, len(rows))
        return []

    questions = [r["question"] for r in rows]
    clusters = _cluster_by_keywords(questions)

    # Fetch existing pending/approved topics so we don't duplicate
    async with pool.acquire() as conn:
        existing = await conn.fetch(
            """SELECT topic FROM knowledge_suggestions
               WHERE project_id = $1 AND status IN ('pending', 'approved')""",
            project_id,
        )
    existing_topics = {r["topic"].lower() for r in existing}

    created: list[dict] = []
    for topic, cluster_qs in clusters.items():
        if len(cluster_qs) < _MIN_CLUSTER_SIZE:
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
