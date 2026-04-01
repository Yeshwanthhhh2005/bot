"""
Tests for server/embedding.py — vector embedding generation.
All OpenAI API calls are mocked; no real network traffic.
"""
from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from server.embedding import EMBEDDING_DIM, get_embeddings_batch


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_embedding_response(texts: list[str], dim: int = EMBEDDING_DIM):
    """Build a mock openai embeddings.create() response."""
    items = []
    for i, _ in enumerate(texts):
        item = MagicMock()
        item.embedding = [float(i + 1) / 1000.0] * dim
        items.append(item)
    resp = MagicMock()
    resp.data = items
    return resp


# ── Tests ─────────────────────────────────────────────────────────────────────

async def test_embed_empty_list():
    """Empty input → empty output, no API call made."""
    result = await get_embeddings_batch([])
    assert result == []


async def test_embed_no_api_key(monkeypatch):
    """When OPENAI_API_KEY is empty, returns zero vectors (mock fallback)."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # Clear the settings cache so monkeypatched env is picked up
    from server.config import get_settings
    get_settings.cache_clear()

    result = await get_embeddings_batch(["hello", "world"])

    assert len(result) == 2
    assert all(v == 0.0 for v in result[0])
    assert len(result[0]) == EMBEDDING_DIM

    # Restore
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy")
    get_settings.cache_clear()


async def test_embed_single_text():
    """One text → one 1536-dim vector."""
    fake_resp = _make_embedding_response(["hello"])
    with patch(
        "server.embedding._get_embeddings_openai_async",
        AsyncMock(return_value=[fake_resp.data[0].embedding]),
    ):
        result = await get_embeddings_batch(["hello"])

    assert len(result) == 1
    assert len(result[0]) == EMBEDDING_DIM


async def test_embed_batch_returns_correct_count():
    """100 texts → 100 vectors returned."""
    texts = [f"text_{i}" for i in range(100)]
    fake_vecs = [[0.1] * EMBEDDING_DIM for _ in texts]

    with patch(
        "server.embedding._get_embeddings_openai_async",
        AsyncMock(return_value=fake_vecs),
    ):
        result = await get_embeddings_batch(texts)

    assert len(result) == 100
    assert all(len(v) == EMBEDDING_DIM for v in result)


async def test_embed_api_failure_then_success():
    """
    First call raises an exception; second call succeeds.
    get_embeddings_batch should retry and return the successful result.
    """
    fake_vec = [0.5] * EMBEDDING_DIM
    call_count = 0

    async def flaky_embed(texts):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("transient API error")
        return [fake_vec for _ in texts]

    with patch("server.embedding._get_embeddings_openai_async", side_effect=flaky_embed):
        result = await get_embeddings_batch(["test text"])

    assert call_count == 2, f"Expected 2 calls (retry), got {call_count}"
    assert len(result) == 1
    assert result[0] == fake_vec


async def test_embed_api_all_retries_exhausted():
    """
    If every retry fails, get_embeddings_batch raises the last exception.
    """
    async def always_fail(texts):
        raise ConnectionError("API down")

    with patch("server.embedding._get_embeddings_openai_async", side_effect=always_fail):
        with pytest.raises(ConnectionError, match="API down"):
            await get_embeddings_batch(["text"])


async def test_embed_vectors_are_float_lists():
    """Returned vectors contain Python floats."""
    fake_vec = [float(i) * 0.001 for i in range(EMBEDDING_DIM)]
    with patch(
        "server.embedding._get_embeddings_openai_async",
        AsyncMock(return_value=[fake_vec]),
    ):
        result = await get_embeddings_batch(["check types"])

    assert isinstance(result[0], list)
    assert all(isinstance(x, float) for x in result[0])
