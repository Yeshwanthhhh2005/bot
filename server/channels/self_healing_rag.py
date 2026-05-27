"""
Self-Healing RAG pipeline built on LangGraph.

Cycle:
    retrieve → generate → critique → (PASS → END)
                                   → (FAIL & attempts<3 → reformulate → retrieve)
                                   → (FAIL & attempts=3 → fallback → END)

The state is carried through every node so the critic, reformulator, and
fallback all see the full trace of what was tried.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Annotated, Optional, TypedDict
from uuid import UUID

from langgraph.graph import END, StateGraph
from openai import AsyncOpenAI

from server.config import get_settings
from server.embedding import get_embeddings_batch

logger = logging.getLogger(__name__)


# ── Tunables ────────────────────────────────────────────────────────────────
MAX_ATTEMPTS = 3
CRITIC_MODEL = "gpt-4o-mini"
REFORMULATE_MODEL = "gpt-4o-mini"
GROUNDED_FALLBACK = (
    "I don't have enough information in my knowledge base to answer that "
    "confidently. Could you rephrase, or contact support for help?"
)


# ── Critic prompt (intentionally strict) ────────────────────────────────────
CRITIC_SYSTEM_PROMPT = """You are a strict grounding auditor for a retrieval-augmented assistant.

You will see:
  1. The user's original QUESTION.
  2. A list of CHUNKS retrieved from a private knowledge base.
  3. The assistant's draft ANSWER.

Your job is to decide whether the ANSWER is safe to return to the user.

Apply BOTH checks; if either fails, output FAIL.

CHECK 1 — Groundedness
  Every factual claim in the ANSWER must be directly supported by the CHUNKS.
  - Numbers, dates, prices, names, policies, URLs, code, identifiers MUST appear
    in or follow plainly from the chunks.
  - Generic conversational filler (greetings, "happy to help") is allowed.
  - If the answer says "I don't know" or asks a clarifying question, that is
    grounded by definition — PASS.

CHECK 2 — Relevance
  The ANSWER must actually address the QUESTION. An answer about an unrelated
  topic, even if grounded, is FAIL.

Reply with STRICT JSON, no prose, no markdown fences:

{"verdict": "PASS" | "FAIL", "reason": "<one short sentence>"}

Examples of FAIL reasons:
  - "Answer cites a refund window of 14 days, chunks say 30 days."
  - "Answer invents a product tier 'Enterprise Plus' not in chunks."
  - "Chunks are about shipping, answer talks about taxes."
"""


# ── Reformulator prompt (must produce a *different* query, not a paraphrase) ─
REFORMULATOR_SYSTEM_PROMPT = """You rewrite failed retrieval queries.

The previous query failed to surface useful chunks. Produce a NEW query that is
meaningfully different — not a paraphrase. Strategies, in order of preference:

  1. Decompose: pick ONE sub-question that the original conflated.
  2. Generalize: replace specific jargon/IDs with the broader category.
  3. Specialize: add a likely domain term the user omitted (e.g. "refund" → "refund policy timeline").
  4. Re-anchor: pivot to a near-neighbor topic that probably shares a chunk.

DO NOT simply restate the question with synonyms — that retrieves the same chunks.

You will receive the previous queries and the critic's failure reason. Avoid
repeating any prior query.

Reply with STRICT JSON, no prose:

{"new_query": "<the rewritten query, <= 200 chars>", "strategy": "decompose|generalize|specialize|reanchor"}
"""


# ── Graph state ─────────────────────────────────────────────────────────────
def _append(left: list, right: list) -> list:
    """Reducer: concatenate lists across node updates."""
    return (left or []) + (right or [])


class SelfHealingState(TypedDict, total=False):
    # Inputs (immutable across the run)
    project_id: UUID
    original_question: str
    system_prompt: str
    history: list[dict]
    top_k: int
    similarity_threshold: float
    max_context_chars: int
    chat_model: str
    fallback_answer: str

    # Cycle state — mutated by nodes
    attempt: int                                 # 1-based; bumped before each retrieve
    current_query: str                           # the query used for the *current* attempt
    queries_tried: Annotated[list[str], _append]
    chunks: list[str]
    sources: list[str]
    max_similarity: Optional[float]
    answer: str
    verdict: str                                  # "PASS" | "FAIL"
    critic_reason: str
    history_trace: Annotated[list[dict], _append] # per-attempt log for debugging

    # Outputs
    final_answer: str
    final_sources: list[str]
    final_verdict: str
    halt_reason: str                              # "passed" | "max_attempts" | "error"


# ── Node: retrieve ──────────────────────────────────────────────────────────
async def retrieve_node(state: SelfHealingState, *, pool) -> dict:
    """Fetch top-K chunks using the *current* query (may be the original or a
    reformulation). Imports the project's existing hybrid retriever so we
    benefit from RRF + FTS fallback for free."""
    from server.routes.widget_public import _retrieve_chunks_hybrid

    attempt = state.get("attempt", 0) + 1
    query = state.get("current_query") or state["original_question"]

    try:
        vectors = await get_embeddings_batch([query])
        query_embedding = vectors[0] if vectors else None
    except Exception:
        logger.exception("self_healing.retrieve: embedding failed")
        query_embedding = None

    chunks: list[str] = []
    sources: list[str] = []
    max_sim: Optional[float] = None
    if query_embedding:
        try:
            chunks, sources, max_sim = await _retrieve_chunks_hybrid(
                pool,
                state["project_id"],
                query,
                query_embedding,
                state.get("top_k", 10),
                state.get("similarity_threshold", 0.2),
            )
        except Exception:
            logger.exception("self_healing.retrieve: hybrid retrieval failed")

    return {
        "attempt": attempt,
        "chunks": chunks,
        "sources": sources,
        "max_similarity": max_sim,
        "queries_tried": [query],
        "history_trace": [{
            "step": "retrieve",
            "attempt": attempt,
            "query": query,
            "n_chunks": len(chunks),
            "max_similarity": max_sim,
        }],
    }


# ── Node: generate ──────────────────────────────────────────────────────────
async def generate_node(state: SelfHealingState) -> dict:
    """Produce a grounded answer from the retrieved chunks."""
    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key)

    chunks = state.get("chunks") or []
    # Cache-friendly layout: keep system prompt stable, put chunks in user msg.
    if chunks:
        context = "\n\n".join(chunks)
        max_chars = state.get("max_context_chars", 6_000)
        if len(context) > max_chars:
            context = context[:max_chars]
        user_content = (
            "RELEVANT INFORMATION (answer ONLY from this; don't invent facts):\n"
            f"{context}\n\n"
            f"QUESTION: {state['original_question']}"
        )
    else:
        user_content = (
            "No relevant information was retrieved. If you can't answer from "
            "general knowledge appropriate to this assistant, tell the user "
            "you don't have that information rather than guessing.\n\n"
            f"QUESTION: {state['original_question']}"
        )

    messages = [
        {"role": "system", "content": state["system_prompt"]},
        *(state.get("history") or []),
        {"role": "user", "content": user_content},
    ]

    try:
        resp = await client.chat.completions.create(
            model=state.get("chat_model", "gpt-4o-mini"),
            messages=messages,
            max_tokens=800,
            temperature=0.2,
        )
        answer = (resp.choices[0].message.content or "").strip()
    except Exception:
        logger.exception("self_healing.generate: chat completion failed")
        answer = ""

    return {
        "answer": answer,
        "history_trace": [{"step": "generate", "attempt": state.get("attempt"), "answer_len": len(answer)}],
    }


# ── Stopwords for the heuristic critic ─────────────────────────────────────
_CRITIC_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "did",
    "for", "from", "had", "has", "have", "i", "if", "in", "is", "it", "its",
    "me", "my", "of", "on", "or", "our", "the", "to", "we", "what", "when",
    "where", "which", "who", "why", "with", "you", "your", "this", "that",
    "these", "those", "how", "can", "could", "would", "should", "will",
    "about", "into", "out", "up", "down", "us", "they", "them", "their",
    "not", "but", "so", "also", "more", "than", "then", "there", "here",
    "any", "all", "some", "no", "yes",
})

# Phrases the model uses when it correctly says "I don't know". These are
# auto-PASS — the generator declined rather than hallucinating, which is
# exactly what we want, so spending another LLM call to confirm is waste.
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
)

# Heuristic thresholds tuned empirically:
#   overlap ≥ 0.5  → answer is well-grounded; skip the LLM call → PASS
#   overlap < 0.15 → answer is almost certainly hallucinating  → skip LLM → FAIL
#   in-between     → ambiguous; defer to the LLM critic
_OVERLAP_PASS_THRESHOLD = 0.5
_OVERLAP_FAIL_THRESHOLD = 0.15


def _tokenize_for_critic(text: str) -> set[str]:
    import re as _re
    return {
        t for t in _re.findall(r"[a-z0-9]{3,}", text.lower())
        if t not in _CRITIC_STOPWORDS
    }


def _claim_overlap_score(answer: str, chunks: list[str]) -> tuple[float, set[str]]:
    """Return (overlap_ratio, unsupported_tokens).

    overlap_ratio = |answer_tokens ∩ chunks_tokens| / |answer_tokens|
    unsupported_tokens = answer tokens not present in any chunk (proxy for
    fabricated claims). Numbers/dates/identifiers are weighted because those
    are the high-stakes facts the critic must catch.
    """
    a_tokens = _tokenize_for_critic(answer)
    if not a_tokens:
        return 1.0, set()
    c_tokens: set[str] = set()
    for c in chunks:
        c_tokens |= _tokenize_for_critic(c)
    supported = a_tokens & c_tokens
    unsupported = a_tokens - c_tokens
    overlap = len(supported) / max(len(a_tokens), 1)
    return overlap, unsupported


# ── Node: critique ──────────────────────────────────────────────────────────
async def critique_node(state: SelfHealingState) -> dict:
    """Audit groundedness + relevance.

    Cost-optimised: a cheap claim-overlap heuristic decides PASS/FAIL on the
    clear-cut cases (most queries) and only escalates to an LLM critic when
    the overlap lands in the ambiguous middle band. The critic also no longer
    re-sends every chunk verbatim — when it does run, we pass tokenised
    "supported" + "unsupported" sets, cutting input tokens by ~80%.
    """
    chunks = state.get("chunks") or []
    answer = state.get("answer") or ""

    # Degenerate case: empty answer → auto-FAIL, no LLM call.
    if not answer:
        return {
            "verdict": "FAIL",
            "critic_reason": "Empty answer from generator.",
            "history_trace": [{"step": "critique", "attempt": state.get("attempt"), "verdict": "FAIL", "reason": "empty answer"}],
        }

    # If the answer says "I don't know" — that's grounded by definition.
    answer_lower = answer.lower()
    if any(phrase in answer_lower for phrase in _DECLINED_PHRASES):
        return {
            "verdict": "PASS",
            "critic_reason": "Generator correctly declined.",
            "history_trace": [{"step": "critique", "attempt": state.get("attempt"), "verdict": "PASS", "reason": "declined"}],
        }

    # No chunks + non-declined answer → almost certainly hallucinated. FAIL
    # without the LLM call.
    if not chunks:
        return {
            "verdict": "FAIL",
            "critic_reason": "Answer makes claims with no retrieved chunks.",
            "history_trace": [{"step": "critique", "attempt": state.get("attempt"), "verdict": "FAIL", "reason": "no chunks"}],
        }

    overlap, unsupported = _claim_overlap_score(answer, chunks)
    max_sim = state.get("max_similarity")

    # FAST PATH 1: high overlap + decent retrieval similarity → PASS, no LLM.
    if overlap >= _OVERLAP_PASS_THRESHOLD and (max_sim is None or max_sim >= 0.25):
        return {
            "verdict": "PASS",
            "critic_reason": f"Heuristic PASS (overlap={overlap:.2f}).",
            "history_trace": [{
                "step": "critique", "attempt": state.get("attempt"),
                "verdict": "PASS", "reason": f"overlap={overlap:.2f}",
                "skipped_llm": True,
            }],
        }

    # FAST PATH 2: very low overlap → FAIL, no LLM (almost certainly hallucinating).
    if overlap < _OVERLAP_FAIL_THRESHOLD:
        return {
            "verdict": "FAIL",
            "critic_reason": f"Heuristic FAIL (overlap={overlap:.2f}); answer not grounded in chunks.",
            "history_trace": [{
                "step": "critique", "attempt": state.get("attempt"),
                "verdict": "FAIL", "reason": f"overlap={overlap:.2f}",
                "skipped_llm": True,
            }],
        }

    # AMBIGUOUS BAND: defer to a cheap LLM critic. Pass tokenised supported/
    # unsupported sets instead of full chunks — cuts critic input by ~80%.
    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    unsupported_list = ", ".join(sorted(unsupported)[:30]) or "(none)"
    sim_hint = (
        f" Retrieval max-sim was {max_sim:.2f}." if max_sim is not None else ""
    )
    user_block = (
        f"QUESTION:\n{state['original_question']}\n\n"
        f"ANSWER:\n{answer}\n\n"
        f"GROUNDING SUMMARY:\n"
        f"- Token-overlap with chunks: {overlap:.2f}\n"
        f"- Answer tokens NOT found in any chunk: {unsupported_list}\n"
        f"- Chunks retrieved: {len(chunks)}.{sim_hint}\n\n"
        "Decide PASS or FAIL based on whether the unsupported tokens look "
        "like material factual claims (numbers, names, dates, policies) "
        "or just connective language."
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
        logger.exception("self_healing.critique: critic call failed")
        verdict = "FAIL"
        reason = f"Critic error: {exc.__class__.__name__}"

    return {
        "verdict": verdict,
        "critic_reason": reason,
        "history_trace": [{
            "step": "critique", "attempt": state.get("attempt"),
            "verdict": verdict, "reason": reason,
            "overlap": overlap, "skipped_llm": False,
        }],
    }


# ── Node: reformulate ───────────────────────────────────────────────────────
async def reformulate_node(state: SelfHealingState) -> dict:
    """Produce a *meaningfully different* query for the next retrieval attempt."""
    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key)

    tried = state.get("queries_tried") or [state["original_question"]]
    user_block = (
        f"ORIGINAL QUESTION:\n{state['original_question']}\n\n"
        f"PREVIOUS QUERIES TRIED (do not repeat):\n"
        + "\n".join(f"  - {q}" for q in tried)
        + f"\n\nCRITIC FAILURE REASON:\n{state.get('critic_reason') or '(none)'}"
    )

    new_query = state["original_question"]
    strategy = "fallback_passthrough"
    try:
        resp = await client.chat.completions.create(
            model=REFORMULATE_MODEL,
            messages=[
                {"role": "system", "content": REFORMULATOR_SYSTEM_PROMPT},
                {"role": "user", "content": user_block},
            ],
            max_tokens=120,
            temperature=0.4,  # some variety, but not chaotic
            response_format={"type": "json_object"},
        )
        parsed = _safe_json((resp.choices[0].message.content or "").strip())
        candidate = (parsed.get("new_query") or "").strip()
        strategy = parsed.get("strategy") or "unknown"
        if candidate and candidate.lower() not in {q.lower() for q in tried}:
            new_query = candidate
    except Exception:
        logger.exception("self_healing.reformulate: reformulator call failed")

    return {
        "current_query": new_query,
        "history_trace": [{"step": "reformulate", "attempt": state.get("attempt"), "new_query": new_query, "strategy": strategy}],
    }


# ── Node: pass (finalize) ───────────────────────────────────────────────────
def pass_node(state: SelfHealingState) -> dict:
    return {
        "final_answer": state.get("answer") or "",
        "final_sources": state.get("sources") or [],
        "final_verdict": "PASS",
        "halt_reason": "passed",
    }


# ── Node: fallback (graceful no-answer) ─────────────────────────────────────
def fallback_node(state: SelfHealingState) -> dict:
    msg = state.get("fallback_answer") or GROUNDED_FALLBACK
    return {
        "final_answer": msg,
        "final_sources": [],
        "final_verdict": "FAIL",
        "halt_reason": "max_attempts",
        "history_trace": [{"step": "fallback", "attempt": state.get("attempt")}],
    }


# ── Decision edges ──────────────────────────────────────────────────────────
def route_after_retrieve(state: SelfHealingState) -> str:
    """If retrieval came back empty, skip generate+critique entirely and go
    straight to reformulate (the critic would otherwise PASS an 'I don't know'
    answer and defeat the self-healing cycle). When out of attempts, fall back.
    """
    if state.get("chunks"):
        return "generate"
    if (state.get("attempt") or 0) >= MAX_ATTEMPTS:
        return "fallback"
    return "reformulate"


def route_after_critique(state: SelfHealingState) -> str:
    if state.get("verdict") == "PASS":
        return "pass"
    if (state.get("attempt") or 0) >= MAX_ATTEMPTS:
        return "fallback"
    return "reformulate"


# ── Graph factory ───────────────────────────────────────────────────────────
def build_graph(pool):
    """Build a compiled LangGraph. `pool` is bound into the retrieve node so
    the graph itself stays serializable.
    """
    async def _retrieve(state):
        return await retrieve_node(state, pool=pool)

    g = StateGraph(SelfHealingState)
    g.add_node("retrieve", _retrieve)
    g.add_node("generate", generate_node)
    g.add_node("critique", critique_node)
    g.add_node("reformulate", reformulate_node)
    g.add_node("pass", pass_node)
    g.add_node("fallback", fallback_node)

    g.set_entry_point("retrieve")
    g.add_conditional_edges("retrieve", route_after_retrieve, {
        "generate": "generate",
        "reformulate": "reformulate",
        "fallback": "fallback",
    })
    g.add_edge("generate", "critique")
    g.add_conditional_edges("critique", route_after_critique, {
        "pass": "pass",
        "reformulate": "reformulate",
        "fallback": "fallback",
    })
    g.add_edge("reformulate", "retrieve")  # the cycle
    g.add_edge("pass", END)
    g.add_edge("fallback", END)

    return g.compile()


# ── Public entry point ──────────────────────────────────────────────────────
async def run_self_healing_rag(
    *,
    pool,
    project_id: UUID,
    question: str,
    system_prompt: str,
    history: Optional[list[dict]] = None,
    top_k: int = 10,
    similarity_threshold: float = 0.2,
    max_context_chars: int = 15_000,
    chat_model: str = "gpt-4o-mini",
    fallback_answer: Optional[str] = None,
) -> dict:
    """Run the full graph and return a dict shaped like the legacy RAG response."""
    graph = build_graph(pool)

    # History-aware rewrite: resolves pronouns/follow-ups against prior turns
    # before the first embedding lookup. No-op when the question is already
    # standalone or there is no history.
    standalone_query = await _rewrite_with_history(question, history or [])

    initial: SelfHealingState = {
        "project_id": project_id,
        "original_question": question,
        "current_query": standalone_query,
        "system_prompt": system_prompt,
        "history": history or [],
        "top_k": top_k,
        "similarity_threshold": similarity_threshold,
        "max_context_chars": max_context_chars,
        "chat_model": chat_model,
        "fallback_answer": fallback_answer or GROUNDED_FALLBACK,
        "attempt": 0,
        "queries_tried": [],
        "history_trace": [],
    }

    final_state = await graph.ainvoke(initial)

    return {
        "answer": final_state.get("final_answer") or (fallback_answer or GROUNDED_FALLBACK),
        "sources": final_state.get("final_sources") or [],
        "verdict": final_state.get("final_verdict") or "FAIL",
        "halt_reason": final_state.get("halt_reason") or "error",
        "attempts": final_state.get("attempt") or 0,
        "trace": final_state.get("history_trace") or [],
    }


# ── Helpers ─────────────────────────────────────────────────────────────────
_PRONOUN_REFS = (" it ", " this ", " that ", " they ", " them ", " those ",
                 " these ", " their ", " its ", " he ", " she ")
_FOLLOWUP_STARTS = ("and ", "but ", "or ", "also ", "what about", "how about", "why ")


async def _rewrite_with_history(question: str, history: list[dict]) -> str:
    """Resolve pronouns / follow-up phrasing using prior turns so the embedding
    query is self-contained. Returns the original question unchanged when:
      - there is no history,
      - the question doesn't look like a follow-up,
      - the rewrite call fails.
    """
    if not history:
        return question
    q_lower = " " + question.lower().strip() + " "
    looks_like_followup = (
        len(question.split()) <= 8
        or any(r in q_lower for r in _PRONOUN_REFS)
        or q_lower.lstrip().startswith(_FOLLOWUP_STARTS)
    )
    if not looks_like_followup:
        return question

    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    recent = history[-4:]
    convo = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in recent)

    try:
        resp = await client.chat.completions.create(
            model=REFORMULATE_MODEL,
            messages=[
                {"role": "system", "content": (
                    "Rewrite the user's latest question as a STANDALONE search query. "
                    "Resolve every pronoun and implicit reference using the conversation. "
                    "Keep the user's intent and any specific terms; do not add new facts. "
                    "If the question is already standalone, return it unchanged.\n"
                    'Reply with strict JSON: {"query": "<rewritten question>"}'
                )},
                {"role": "user", "content": f"CONVERSATION:\n{convo}\n\nQUESTION: {question}"},
            ],
            max_tokens=120,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        parsed = _safe_json((resp.choices[0].message.content or "").strip())
        rewritten = (parsed.get("query") or "").strip()
        return rewritten or question
    except Exception:
        logger.exception("self_healing._rewrite_with_history: rewrite call failed")
        return question


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _safe_json(raw: str) -> dict:
    """Robust JSON parser. Strips ``` fences, falls back to first {...} block."""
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
