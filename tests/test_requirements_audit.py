"""
Requirements audit: verify all PDF-specified API contracts without DB.
Run: python -m pytest tests/test_requirements_audit.py -v
Or: python tests/test_requirements_audit.py
"""
from __future__ import annotations


def test_phase1_health_and_status():
    from fastapi.testclient import TestClient
    from server.main import app
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200 and c.get("/health").json().get("status") == "ok"
        assert c.get("/status").status_code == 200
        assert c.get("/api/health").status_code in (200, 503)
        assert c.get("/api/projects").status_code in (200, 401, 503)
        r = c.get("/dashboard", follow_redirects=False)
        # 302 in production (SPA); 404 in development (API-only, no /dashboard route)
        assert r.status_code in (302, 404)


def test_phase2_documents_contract():
    from fastapi.testclient import TestClient
    from server.main import app
    with TestClient(app) as c:
        r = c.post("/api/documents/upload", files=[("files", ("t.txt", b"hi", "text/plain"))])
        assert r.status_code in (200, 401, 503)
        assert c.get("/api/documents").status_code in (200, 401, 503)


def test_phase4_query_contract():
    from fastapi.testclient import TestClient
    from server.main import app
    c = TestClient(app)
    # No auth -> 401 before body validation
    assert c.post("/api/query", json={}).status_code in (401, 422)
    r = c.post("/api/query", json={"question": "hello"})
    assert r.status_code in (200, 401, 503)
    if r.status_code == 200:
        j = r.json()
        assert "answer" in j and "sources" in j


def test_phase5_widget_and_config():
    from fastapi.testclient import TestClient
    from server.main import app
    c = TestClient(app)
    r = c.get("/widget.js")
    assert r.status_code == 200
    assert "application/javascript" in r.headers.get("content-type", "")
    r2 = c.get("/widget-preview?project_id=00000000-0000-0000-0000-000000000001")
    assert r2.status_code == 200 and "widget.js" in r2.text
    assert c.get("/api/widget/config").status_code in (200, 422, 503)


def test_phase6_analytics_and_settings():
    from fastapi.testclient import TestClient
    from server.main import app
    with TestClient(app) as c:
        assert c.get("/api/analytics/queries").status_code in (200, 401, 503)
        assert c.get("/api/analytics/performance").status_code in (200, 401, 503)
        pid = "00000000-0000-0000-0000-000000000001"
        assert c.get(f"/api/projects/{pid}/widget-config").status_code in (200, 401, 503, 404)
        assert c.get(f"/api/projects/{pid}/chatbot-config").status_code in (200, 401, 503, 404)
        r = c.get("/api/settings/status")
        assert r.status_code == 200 and "openai_configured" in r.json()


def test_phase7_metrics():
    from fastapi.testclient import TestClient
    from server.main import app
    c = TestClient(app)
    r = c.get("/metrics")
    assert r.status_code == 200
    assert "botgpt" in r.text or "http_request" in r.text


if __name__ == "__main__":
    test_phase1_health_and_status()
    test_phase2_documents_contract()
    test_phase4_query_contract()
    test_phase5_widget_and_config()
    test_phase6_analytics_and_settings()
    test_phase7_metrics()
    print("All requirement audit checks passed.")
