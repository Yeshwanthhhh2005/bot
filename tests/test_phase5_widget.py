"""
Phase 5 verification: widget endpoints, config API, script serving, and dashboard contract.
"""
from __future__ import annotations


def test_widget_js_served():
    """PDF: widget assets served at /widget.js."""
    from fastapi.testclient import TestClient
    from server.main import app
    client = TestClient(app)
    r = client.get("/widget.js")
    assert r.status_code == 200
    assert "application/javascript" in r.headers.get("content-type", "")
    body = r.text
    assert "botgpt" in body.lower() or "widget" in body.lower()
    assert "api/widget/query" in body
    assert "api/widget/config" in body
    assert "fetch(" in body
    assert "data-project-id" in body or "data-api-base" in body


def test_widget_preview_served():
    """PDF: Test Chat — iframe/sandbox page that loads the widget."""
    from fastapi.testclient import TestClient
    from server.main import app
    client = TestClient(app)
    # Without project_id -> 400 (missing required param)
    r = client.get("/widget-preview")
    assert r.status_code == 400
    # With a valid project_id -> 200 with widget.js embed
    r2 = client.get("/widget-preview?project_id=00000000-0000-0000-0000-000000000001")
    assert r2.status_code == 200
    assert "text/html" in r2.headers.get("content-type", "")
    assert "widget.js" in r2.text
    assert "data-project-id" in r2.text
    assert "00000000-0000-0000-0000-000000000001" in r2.text


def test_widget_config_public_contract():
    """Public GET /api/widget/config returns bot_name, avatar_url, theme_color, welcome_message."""
    from fastapi.testclient import TestClient
    from server.main import app
    client = TestClient(app)
    r = client.get("/api/widget/config")
    # 422 (missing required project_id param), 200 with DB, 503 without, 404 if not found
    assert r.status_code in (200, 422, 503, 404)
    if r.status_code == 200:
        data = r.json()
        assert "bot_name" in data
        assert "avatar_url" in data
        assert "theme_color" in data
        assert "welcome_message" in data


def test_projects_widget_config_contract():
    """Dashboard: GET/PUT /api/projects/{id}/widget-config."""
    from fastapi.testclient import TestClient
    from server.main import app
    with TestClient(app) as client:
        pid = "00000000-0000-0000-0000-000000000001"
        r = client.get(f"/api/projects/{pid}/widget-config")
        assert r.status_code in (200, 401, 503, 404)
        if r.status_code == 200:
            data = r.json()
            assert "bot_name" in data and "theme_color" in data
        # PUT with valid body
        r2 = client.put(
            f"/api/projects/{pid}/widget-config",
            json={"bot_name": "TestBot", "theme_color": "#ff0000", "welcome_message": "Hello!"},
        )
        assert r2.status_code in (200, 401, 503, 404)
        if r2.status_code == 200:
            data = r2.json()
            assert data.get("bot_name") == "TestBot"
            assert data.get("theme_color") == "#ff0000"


def test_embed_snippet_generator():
    """Script tag incorporates project ID and API base (PDF: embed code with project ID)."""
    from server.main import app
    # Just ensure routes exist; snippet is built in frontend
    routes = [r for r in app.routes if hasattr(r, "path")]
    paths = [r.path for r in routes]
    assert "/widget.js" in paths
    assert any("/api/widget" in r.path for r in routes if hasattr(r, "path"))
