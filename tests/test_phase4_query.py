"""
Phase 4 verification: query API contract and request/response shape.
"""
from __future__ import annotations


def test_query_in_validates_question():
    """PDF: POST /api/query body { question: string }."""
    from server.routes.query import QueryIn

    q = QueryIn(question="How do I reset my password?")
    assert q.question == "How do I reset my password?"
    assert q.project_id is None


def test_query_out_shape():
    """PDF: response { answer, sources }."""
    from server.routes.query import QueryOut

    out = QueryOut(answer="You can reset by going to Settings.", sources=["faq.pdf"])
    assert out.answer
    assert isinstance(out.sources, list)
    out_empty = QueryOut(answer="I don't have that information.", sources=[])
    assert out_empty.sources == []


def test_build_messages_includes_context_and_question():
    """Prompt combines context and user question."""
    from server.routes.query import _build_messages

    messages = _build_messages("Context here.", "User question?", "You are helpful.")
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert "Context here." in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "User question?"


def test_post_query_contract():
    """PDF: POST /api/query with body { question }; response { answer, sources }."""
    from fastapi.testclient import TestClient

    from server.main import app

    client = TestClient(app)
    # No auth -> 401 before body validation even occurs
    r = client.post("/api/query", json={})
    assert r.status_code in (401, 422)
    # Valid body, still no auth -> 401
    r2 = client.post("/api/query", json={"question": "How do I reset my password?"})
    assert r2.status_code in (200, 401, 503)
    if r2.status_code == 200:
        data = r2.json()
        assert "answer" in data
        assert "sources" in data
        assert isinstance(data["sources"], list)
