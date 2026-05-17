"""
Tests for POST/GET/DELETE /api/documents routes.
Auth is overridden via FastAPI dependency injection.
DB and filesystem are mocked to avoid needing a real Postgres or disk.
"""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Shared test data ──────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
TEST_DOC_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
FAKE_TOKEN_DATA = TokenData(user_id=TEST_USER_ID, email="doc_test@example.com")


def _auth_override():
    return FAKE_TOKEN_DATA


@pytest.fixture(autouse=True)
def override_auth():
    """Replace JWT verification with a stub for all tests in this module."""
    app.dependency_overrides[get_current_user] = _auth_override
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def fake_pool():
    """
    Minimal asyncpg pool mock.  Returns sensible defaults for each route.
    Tests that need specific query results can configure conn.fetchrow / fetch.
    """
    now = datetime.now(timezone.utc)
    default_doc_row = {
        "id": TEST_DOC_ID,
        "filename": "test.txt",
        "status": "processing",
        "created_at": now,
        "error_message": None,
        "reprocess_count": 0,
        "embedded_chunks": 0,
    }
    # user_id required by check_project_permission (Phase 5 RBAC).
    # Include enough columns to cover whatever other code paths read.
    project_row = {
        "id": TEST_PROJECT_ID,
        "user_id": TEST_USER_ID,
        "role": "owner",
        "bot_type": "rag",
        "allowed_origins": [],
        "widget_config": "{}",
        "chatbot_config": "{}",
    }

    conn = MagicMock()
    # fetchrow returns a project row for ownership checks, then a doc row
    conn.fetchrow = AsyncMock(side_effect=[project_row, default_doc_row, default_doc_row, default_doc_row, default_doc_row, default_doc_row, default_doc_row])
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock(return_value="INSERT 1")

    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)

    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    pool._conn = conn
    return pool


# ── Upload tests ──────────────────────────────────────────────────────────────

async def test_upload_txt(async_client: AsyncClient, fake_pool, tmp_path):
    """POST a .txt file → 200 with document id and status 'processing'."""
    now = datetime.now(timezone.utc)
    insert_row = {"id": TEST_DOC_ID, "created_at": now}
    # user_id required by check_project_permission (Phase 5 RBAC).
    # Include enough columns to cover whatever other code paths read.
    project_row = {
        "id": TEST_PROJECT_ID,
        "user_id": TEST_USER_ID,
        "role": "owner",
        "bot_type": "rag",
        "allowed_origins": [],
        "widget_config": "{}",
        "chatbot_config": "{}",
    }

    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[project_row, insert_row, insert_row, insert_row, insert_row, insert_row, insert_row])
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock(return_value="INSERT 1")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    upload_root = tmp_path / "uploads"
    upload_root.mkdir()

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.documents._upload_root", return_value=upload_root), \
         patch("server.routes.documents._process_document_task", AsyncMock()):

        files = {"files": ("hello.txt", io.BytesIO(b"Hello world content"), "text/plain")}
        resp = await async_client.post(
            f"/api/documents/upload?project_id={TEST_PROJECT_ID}",
            files=files,
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert isinstance(data, list)
    assert data[0]["status"] == "processing"


async def test_upload_invalid_extension(async_client: AsyncClient, fake_pool, tmp_path):
    """POST an .exe file → 400 bad request (post-RBAC: permission passes first,
    then the extension check fires)."""
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=fake_pool)), \
         patch("server.routes.documents._upload_root", return_value=upload_root):

        files = {"files": ("malware.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
        resp = await async_client.post(
            f"/api/documents/upload?project_id={TEST_PROJECT_ID}",
            files=files,
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 400
    assert "not allowed" in resp.json().get("detail", "").lower()


async def test_upload_too_large(async_client: AsyncClient, tmp_path):
    """POST a file larger than 50 MB → 400."""
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()
    now = datetime.now(timezone.utc)
    insert_row = {"id": TEST_DOC_ID, "created_at": now}
    # user_id required by check_project_permission (Phase 5 RBAC).
    # Include enough columns to cover whatever other code paths read.
    project_row = {
        "id": TEST_PROJECT_ID,
        "user_id": TEST_USER_ID,
        "role": "owner",
        "bot_type": "rag",
        "allowed_origins": [],
        "widget_config": "{}",
        "chatbot_config": "{}",
    }

    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[project_row, insert_row, insert_row, insert_row, insert_row, insert_row, insert_row])
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock(return_value="INSERT 1")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    big_content = b"x" * (51 * 1024 * 1024)  # 51 MB

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.documents._upload_root", return_value=upload_root):

        files = {"files": ("big.txt", io.BytesIO(big_content), "text/plain")}
        resp = await async_client.post(
            f"/api/documents/upload?project_id={TEST_PROJECT_ID}",
            files=files,
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 400
    assert "too large" in resp.json().get("detail", "").lower()


# ── List documents tests ──────────────────────────────────────────────────────

async def test_list_documents(async_client: AsyncClient):
    """GET /api/documents → 200 with items list."""
    now = datetime.now(timezone.utc)
    # user_id required by check_project_permission (Phase 5 RBAC).
    # Include enough columns to cover whatever other code paths read.
    project_row = {
        "id": TEST_PROJECT_ID,
        "user_id": TEST_USER_ID,
        "role": "owner",
        "bot_type": "rag",
        "allowed_origins": [],
        "widget_config": "{}",
        "chatbot_config": "{}",
    }
    count_row = {"n": 1}
    doc_rows = [{
        "id": TEST_DOC_ID,
        "filename": "sample.txt",
        "status": "done",
        "created_at": now,
        "error_message": None,
    }]
    chunk_rows = [{"document_id": TEST_DOC_ID, "total": 5, "embedded": 5}]

    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[project_row, count_row, count_row, count_row, count_row, count_row, count_row])
    conn.fetch = AsyncMock(side_effect=[doc_rows, chunk_rows])
    conn.execute = AsyncMock(return_value="")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.documents._upload_root", return_value=MagicMock(
             __truediv__=lambda s, x: MagicMock(exists=lambda: False)
         )):

        resp = await async_client.get(
            f"/api/documents?project_id={TEST_PROJECT_ID}",
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "total" in body


# ── Delete document tests ─────────────────────────────────────────────────────

async def test_delete_document(async_client: AsyncClient, tmp_path):
    """DELETE /api/documents/{id} → 204 no content."""
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="DELETE 1")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    doc_dir = tmp_path / str(TEST_DOC_ID)
    doc_dir.mkdir()

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.documents._upload_root", return_value=tmp_path):

        resp = await async_client.delete(
            f"/api/documents/{TEST_DOC_ID}",
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 204


async def test_delete_document_not_found(async_client: AsyncClient):
    """DELETE on a doc the user doesn't own → 404."""
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="DELETE 0")  # 0 rows deleted
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)):
        resp = await async_client.delete(
            f"/api/documents/{TEST_DOC_ID}",
            headers={"Authorization": "Bearer fake"},
        )

    assert resp.status_code == 404
