"""
Phase 3 verification: embedding module and API shape (no DB required).
"""
from __future__ import annotations


def test_embedding_mock_returns_correct_shape():
    """PDF: mock zero vectors when no API key; 1536 dimensions (text-embedding-3-small)."""
    import asyncio
    from unittest.mock import patch

    from server.embedding import get_embeddings_batch, EMBEDDING_DIM

    with patch("server.embedding.get_settings") as m:
        m.return_value.openai_api_key = ""
        m.return_value.embedding_dimensions = EMBEDDING_DIM
        vectors = asyncio.run(get_embeddings_batch(["hello", "world"]))
    assert len(vectors) == 2
    assert len(vectors[0]) == EMBEDDING_DIM == 1536
    assert all(x == 0.0 for x in vectors[0])
    assert all(x == 0.0 for x in vectors[1])


def test_embedding_empty_batch():
    import asyncio
    from server.embedding import get_embeddings_batch

    assert asyncio.run(get_embeddings_batch([])) == []


def test_document_out_has_chunks_fields():
    """Phase 3: API returns chunks_total and chunks_embedded for progress UI."""
    from server.routes.documents import DocumentOut
    from uuid import uuid4

    doc = DocumentOut(
        id=uuid4(),
        name="test.pdf",
        status="embedding",
        created_at="2025-01-01T00:00:00Z",
        size_bytes=100,
        chunks_total=10,
        chunks_embedded=3,
    )
    assert doc.chunks_total == 10
    assert doc.chunks_embedded == 3
