"""
Tests for workspace tools and secrets.

Covers:
  - Secret encrypt / decrypt round-trip (unit)
  - Decryption fails when key changes
  - Tool CRUD (list, create, update, delete)
  - OpenAPI import from petstore.yaml fixture (3 operations expected)
  - Secret CRUD (create, list names only, delete)
  - Tool /test endpoint with a mocked HTTP call
  - Cross-project isolation (project B cannot see project A's tools/secrets)
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient

# ── Environment must be set before app import ─────────────────────────────────
os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/testdb")
os.environ.setdefault("SUPABASE_JWT_SECRET", "test-jwt-secret-that-is-long-enough")
# Use HKDF-derived key (no explicit BOTGPT_SECRETS_KEY) — tests the fallback path
os.environ.pop("BOTGPT_SECRETS_KEY", None)

from server.auth import TokenData, get_current_user
from server.main import app

# ── Fixtures directory ─────────────────────────────────────────────────────────
FIXTURES_DIR = Path(__file__).parent / "fixtures"

# ── Test constants ─────────────────────────────────────────────────────────────
USER_A = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
USER_B = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")
PROJECT_A = uuid.UUID("aaaaaaaa-1111-0000-0000-000000000001")
PROJECT_B = uuid.UUID("bbbbbbbb-1111-0000-0000-000000000002")
TOOL_ID = uuid.UUID("cccccccc-0000-0000-0000-000000000001")

TOKEN_A = TokenData(user_id=USER_A, email="a@example.com")
TOKEN_B = TokenData(user_id=USER_B, email="b@example.com")


# ── Auth overrides ─────────────────────────────────────────────────────────────

def _auth_a():
    return TOKEN_A


def _auth_b():
    return TOKEN_B


@pytest.fixture(autouse=True)
def _default_auth_as_a():
    """Default: authenticate as user A."""
    app.dependency_overrides[get_current_user] = _auth_a
    yield
    app.dependency_overrides.pop(get_current_user, None)


# ── Async HTTP client ──────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def client():
    from httpx import ASGITransport
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ── DB mock helpers ────────────────────────────────────────────────────────────

def _make_conn(**kwargs) -> MagicMock:
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=kwargs.get("fetch", []))
    # If the caller didn't specify fetchrow, return a default row that
    # satisfies check_project_permission (added in Phase 5 RBAC).
    default_row = kwargs.get("fetchrow")
    if default_row is None:
        default_row = {"id": PROJECT_A, "user_id": USER_A, "role": "owner"}
    conn.fetchrow = AsyncMock(return_value=default_row)
    conn.execute = AsyncMock(return_value=kwargs.get("execute", "DELETE 1"))
    return conn


def _make_pool(conn: MagicMock) -> MagicMock:
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    return pool


def _tool_row(
    tool_id: uuid.UUID = TOOL_ID,
    project_id: uuid.UUID = PROJECT_A,
    name: str = "my_tool",
    kind: str = "http",
    spec: dict | None = None,
    input_schema: dict | None = None,
) -> dict:
    import datetime
    return {
        "id": tool_id,
        "project_id": project_id,
        "name": name,
        "description": "A test tool",
        "kind": kind,
        "spec": json.dumps(spec or {"method": "POST", "url": "https://example.com/api"}),
        "input_schema": json.dumps(input_schema or {"type": "object", "properties": {}}),
        "requires_confirmation": False,
        "enabled": True,
        "created_at": datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Secret encrypt / decrypt round-trip
# ═══════════════════════════════════════════════════════════════════════════════

def test_encrypt_decrypt_roundtrip():
    """Encrypt then decrypt should return the original plaintext."""
    # Clear cached key so it derives fresh from the test env var
    from server.crypto import secrets as _sec
    _sec._clear_cache()

    from server.crypto.secrets import decrypt, encrypt

    plaintext = "super-secret-api-key-12345"
    ciphertext = encrypt(plaintext)

    assert isinstance(ciphertext, bytes)
    assert plaintext.encode() not in ciphertext  # not stored in plain

    recovered = decrypt(ciphertext)
    assert recovered == plaintext


def test_decrypt_fails_with_wrong_key():
    """Changing the key after encryption makes ciphertext unreadable."""
    from server.crypto import secrets as _sec
    _sec._clear_cache()

    from server.crypto.secrets import encrypt

    ciphertext = encrypt("my-value")

    # Install a different key
    from cryptography.fernet import Fernet as _Fernet
    wrong_key = _Fernet.generate_key().decode()
    _sec._clear_cache()

    original_key = os.environ.pop("BOTGPT_SECRETS_KEY", None)
    try:
        os.environ["BOTGPT_SECRETS_KEY"] = wrong_key
        _sec._clear_cache()
        from server.crypto.secrets import decrypt
        with pytest.raises(ValueError, match="Decryption failed"):
            decrypt(ciphertext)
    finally:
        _sec._clear_cache()
        if original_key is not None:
            os.environ["BOTGPT_SECRETS_KEY"] = original_key
        else:
            os.environ.pop("BOTGPT_SECRETS_KEY", None)
        # Restore HKDF-derived key for subsequent tests
        _sec._clear_cache()


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Tool CRUD
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_list_tools_empty(client: AsyncClient):
    """GET /tools returns [] when project has no tools."""
    conn = _make_conn(
        fetchrow={"user_id": USER_A},  # ownership check
        fetch=[],
    )
    # ownership check returns user_id, then fetch returns empty list
    conn.fetchrow = AsyncMock(return_value={"user_id": USER_A})
    conn.fetch = AsyncMock(return_value=[])
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.get(f"/api/projects/{PROJECT_A}/tools")

    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_create_tool(client: AsyncClient):
    """POST /tools creates a new tool and returns it."""
    row = _tool_row()
    conn = _make_conn(fetchrow=row)
    pool = _make_pool(conn)

    payload = {
        "name": "my_tool",
        "kind": "http",
        "spec": {"method": "POST", "url": "https://example.com/api"},
        "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
    }

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(f"/api/projects/{PROJECT_A}/tools", json=payload)

    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "my_tool"
    assert data["kind"] == "http"


@pytest.mark.asyncio
async def test_create_tool_invalid_schema(client: AsyncClient):
    """POST /tools with an invalid input_schema returns 422."""
    payload = {
        "name": "bad_tool",
        "kind": "http",
        "spec": {},
        "input_schema": {"type": "not_a_valid_type"},  # invalid JSON Schema
    }

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=_make_pool(_make_conn()))), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(f"/api/projects/{PROJECT_A}/tools", json=payload)

    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_update_tool(client: AsyncClient):
    """PATCH /tools/{id} updates the enabled flag."""
    updated_row = _tool_row()
    updated_row = dict(updated_row)
    updated_row["enabled"] = False

    conn = _make_conn(fetchrow=updated_row)
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.patch(
            f"/api/projects/{PROJECT_A}/tools/{TOOL_ID}",
            json={"enabled": False},
        )

    assert resp.status_code == 200
    assert resp.json()["enabled"] is False


@pytest.mark.asyncio
async def test_delete_tool(client: AsyncClient):
    """DELETE /tools/{id} removes the tool."""
    conn = _make_conn(execute="DELETE 1")
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.delete(f"/api/projects/{PROJECT_A}/tools/{TOOL_ID}")

    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_delete_nonexistent_tool(client: AsyncClient):
    """DELETE /tools/{id} returns 404 when not found."""
    conn = _make_conn(execute="DELETE 0")
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.delete(f"/api/projects/{PROJECT_A}/tools/{TOOL_ID}")

    assert resp.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# 3. OpenAPI import — petstore.yaml fixture
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_import_openapi_petstore(client: AsyncClient):
    """Import petstore.yaml; expect exactly 3 tools (listPets, createPet, showPetById)."""
    import datetime

    petstore_yaml = (FIXTURES_DIR / "petstore.yaml").read_text()

    # The import route does INSERT ... ON CONFLICT DO UPDATE and returns the row.
    # We need the mock to return a row for each call to conn.fetchrow.
    calls: list[dict] = []

    def _make_row(name: str) -> dict:
        return {
            "id": uuid.uuid4(),
            "project_id": PROJECT_A,
            "name": name,
            "description": f"Operation {name}",
            "kind": "openapi",
            "spec": json.dumps({"method": "GET", "url_template": "https://petstore.example.com/v1/pets"}),
            "input_schema": json.dumps({"type": "object", "properties": {}}),
            "requires_confirmation": False,
            "enabled": True,
            "created_at": datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
        }

    expected_names = ["listPets", "createPet", "showPetById"]
    fetchrow_results = [_make_row(n) for n in expected_names]
    call_count = 0

    async def _fetchrow_side(*_args, **_kwargs):
        nonlocal call_count
        result = fetchrow_results[min(call_count, len(fetchrow_results) - 1)]
        call_count += 1
        return result

    conn = _make_conn()
    conn.fetchrow = AsyncMock(side_effect=_fetchrow_side)
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/tools/import-openapi",
            json={"raw_yaml": petstore_yaml},
        )

    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert len(data) == len(expected_names)
    returned_names = {t["name"] for t in data}
    assert returned_names == set(expected_names)


@pytest.mark.asyncio
async def test_import_openapi_missing_body(client: AsyncClient):
    """import-openapi with neither url nor raw_yaml returns 400."""
    with patch("server.routes.tools.get_pool", AsyncMock(return_value=_make_pool(_make_conn()))), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/tools/import-openapi",
            json={},
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_import_openapi_invalid_yaml(client: AsyncClient):
    """import-openapi with broken YAML returns 422."""
    with patch("server.routes.tools.get_pool", AsyncMock(return_value=_make_pool(_make_conn()))), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/tools/import-openapi",
            json={"raw_yaml": "not: valid: openapi: yaml: [[["},
        )
    assert resp.status_code == 422


# ═══════════════════════════════════════════════════════════════════════════════
# 4. Secret CRUD
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_create_and_list_secret(client: AsyncClient):
    """POST a secret then GET the list — only names returned, no plaintext."""
    import datetime

    created_row = {
        "name": "MY_API_KEY",
        "created_at": datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
    }
    list_row = {
        "name": "MY_API_KEY",
        "created_at": datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc),
    }

    conn = _make_conn(fetchrow=created_row, fetch=[list_row])
    pool = _make_pool(conn)

    # ``server.routes.secrets`` imports check_project_permission directly from
    # server.permissions — it has its own binding. Patching the tools route's
    # binding doesn't affect it; patch the secrets route's namespace.
    with patch("server.routes.secrets.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.secrets.check_project_permission",
               AsyncMock(return_value="owner")):
        post_resp = await client.post(
            f"/api/projects/{PROJECT_A}/secrets",
            json={"name": "MY_API_KEY", "value": "sk-supersecret"},
        )

    assert post_resp.status_code == 201
    post_data = post_resp.json()
    assert post_data["name"] == "MY_API_KEY"
    assert "value" not in post_data
    assert "ciphertext" not in post_data

    conn2 = _make_conn(fetch=[list_row])
    pool2 = _make_pool(conn2)

    with patch("server.routes.secrets.get_pool", AsyncMock(return_value=pool2)), \
         patch("server.routes.secrets.check_project_permission",
               AsyncMock(return_value="owner")):
        list_resp = await client.get(f"/api/projects/{PROJECT_A}/secrets")

    assert list_resp.status_code == 200
    names = [s["name"] for s in list_resp.json()]
    assert "MY_API_KEY" in names
    # Ensure no value/ciphertext field is present in any item
    for item in list_resp.json():
        assert "value" not in item
        assert "ciphertext" not in item


@pytest.mark.asyncio
async def test_delete_secret(client: AsyncClient):
    """DELETE /secrets/{name} removes the secret."""
    conn = _make_conn(execute="DELETE 1")
    pool = _make_pool(conn)

    with patch("server.routes.secrets.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.secrets.check_project_permission",
               AsyncMock(return_value="owner")):
        resp = await client.delete(f"/api/projects/{PROJECT_A}/secrets/MY_API_KEY")

    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_create_duplicate_secret_returns_409(client: AsyncClient):
    """Attempting to store a secret whose name already exists returns 409."""
    conn = _make_conn()
    conn.fetchrow = AsyncMock(
        side_effect=Exception("duplicate key value violates unique constraint")
    )
    pool = _make_pool(conn)

    with patch("server.routes.secrets.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.secrets.check_project_permission",
               AsyncMock(return_value="owner")):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/secrets",
            json={"name": "DUPE_KEY", "value": "value1"},
        )

    assert resp.status_code == 409


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Tool /test — mocked HTTP call
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_tool_test_mocked_http(client: AsyncClient):
    """POST /tools/{id}/test executes the tool and returns the HTTP response."""
    import httpx as _httpx

    row = _tool_row(
        spec={"method": "GET", "url": "https://api.example.com/data"},
        input_schema={"type": "object", "properties": {}},
    )
    conn = _make_conn(fetchrow=row)
    # secrets query returns nothing (no {{secrets.*}} in spec)
    conn.fetch = AsyncMock(return_value=[])
    pool = _make_pool(conn)

    # Mock httpx response. The executor now uses ``client.stream(...)``
    # (returns an async context manager that yields a response with
    # ``aiter_bytes``) instead of ``client.request(...)``. Build a mock
    # that satisfies both the response surface and the streaming protocol.
    mock_resp = MagicMock()
    mock_resp.content = b'{"result": "ok"}'
    mock_resp.status_code = 200
    mock_resp.is_success = True
    mock_resp.headers = {"content-type": "application/json"}
    mock_resp.json = MagicMock(return_value={"result": "ok"})

    async def _aiter_bytes(chunk_size=None):
        yield b'{"result": "ok"}'
    mock_resp.aiter_bytes = _aiter_bytes
    mock_resp.aread = AsyncMock(return_value=b'{"result": "ok"}')

    # client.stream(method, url, ...) must return an async-context-manager —
    # use a MagicMock with __aenter__/__aexit__ wired to AsyncMock.
    stream_ctx = MagicMock()
    stream_ctx.__aenter__ = AsyncMock(return_value=mock_resp)
    stream_ctx.__aexit__ = AsyncMock(return_value=False)

    mock_http = MagicMock()
    mock_http.stream = MagicMock(return_value=stream_ctx)
    mock_http.request = AsyncMock(return_value=mock_resp)  # back-compat
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    # The URL guard does DNS resolution + RFC1918 / metadata-IP checks.
    # In CI/sandboxed test environments DNS often returns nothing for the
    # synthetic test URLs, which makes the executor return status="denied"
    # before the mocked HTTP client ever fires. Bypass with a no-op so
    # this test focuses purely on the success-path executor wiring.
    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission",
               AsyncMock(return_value="owner")), \
         patch("server.tools.url_guard.validate_tool_url", lambda *a, **k: None), \
         patch("server.tools.executor.httpx.AsyncClient", return_value=mock_http):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/tools/{TOOL_ID}/test",
            json={"arguments": {}},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["status_code"] == 200


@pytest.mark.asyncio
async def test_tool_test_argument_validation_error(client: AsyncClient):
    """POST /test with missing required argument returns status='error' (not 500)."""
    row = _tool_row(
        spec={"method": "POST", "url": "https://api.example.com/search"},
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    )
    conn = _make_conn(fetchrow=row)
    pool = _make_pool(conn)

    with patch("server.routes.tools.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.tools.check_project_permission", AsyncMock(return_value="owner")):
        resp = await client.post(
            f"/api/projects/{PROJECT_A}/tools/{TOOL_ID}/test",
            json={"arguments": {}},  # missing required 'query'
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "error"
    assert "query" in data["error"].lower() or "required" in data["error"].lower()


# ═══════════════════════════════════════════════════════════════════════════════
# 6. Cross-project isolation
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_project_b_cannot_see_project_a_tools(client: AsyncClient):
    """User B is denied access to project A's tools (403).

    The route does ``from server.permissions import check_project_permission``
    at import time, so patching ``server.permissions.check_project_permission``
    does NOT redirect the route's local binding. Patch the route namespace
    instead, where the route actually reads the symbol from.
    """
    app.dependency_overrides[get_current_user] = _auth_b

    from fastapi import HTTPException as _HTTPException
    with patch("server.routes.tools.get_pool",
               AsyncMock(return_value=_make_pool(_make_conn()))), \
         patch("server.routes.tools.check_project_permission",
               AsyncMock(side_effect=_HTTPException(403, detail="access denied"))):
        resp = await client.get(f"/api/projects/{PROJECT_A}/tools")

    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_project_b_cannot_read_project_a_secrets(client: AsyncClient):
    """User B is denied access to project A's secrets (403).

    See the comment on the sibling test above for why we patch the route
    namespace rather than ``server.permissions``.
    """
    app.dependency_overrides[get_current_user] = _auth_b

    from fastapi import HTTPException as _HTTPException
    with patch("server.routes.secrets.get_pool",
               AsyncMock(return_value=_make_pool(_make_conn()))), \
         patch("server.routes.secrets.check_project_permission",
               AsyncMock(side_effect=_HTTPException(403, detail="access denied"))):
        resp = await client.get(f"/api/projects/{PROJECT_A}/secrets")

    assert resp.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════════
# 7. Executor unit tests (no DB, no HTTP)
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_executor_validates_required_arg():
    """execute_tool returns status='error' when a required argument is absent."""
    from server.tools.executor import execute_tool

    tool = {
        "id": TOOL_ID,
        "kind": "http",
        "spec": json.dumps({"method": "GET", "url": "https://example.com"}),
        "input_schema": json.dumps({
            "type": "object",
            "properties": {"q": {"type": "string"}},
            "required": ["q"],
        }),
    }
    pool = _make_pool(_make_conn())

    result = await execute_tool(tool, {}, PROJECT_A, pool, dry_run=True)

    assert result.status == "error"
    assert result.error is not None


@pytest.mark.asyncio
async def test_executor_http_timeout():
    """execute_tool returns status='timeout' on httpx.TimeoutException."""
    import httpx as _httpx
    from server.tools.executor import execute_tool

    tool = {
        "id": TOOL_ID,
        "kind": "http",
        "spec": json.dumps({"method": "GET", "url": "https://slow.example.com"}),
        "input_schema": json.dumps({"type": "object", "properties": {}}),
    }

    # The executor uses ``client.stream(...)``; raising on __aenter__ is what
    # propagates the timeout up to the executor's except branch.
    stream_ctx = MagicMock()
    stream_ctx.__aenter__ = AsyncMock(
        side_effect=_httpx.ReadTimeout("timed out", request=MagicMock())
    )
    stream_ctx.__aexit__ = AsyncMock(return_value=False)

    mock_http = MagicMock()
    mock_http.stream = MagicMock(return_value=stream_ctx)
    mock_http.request = AsyncMock(
        side_effect=_httpx.ReadTimeout("timed out", request=MagicMock())
    )
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    pool = _make_pool(_make_conn())

    # URL guard bypassed — see comment in test_tool_test_mocked_http above.
    # We're isolating the HTTP timeout handling, not URL validation here.
    with patch("server.tools.url_guard.validate_tool_url", lambda *a, **k: None), \
         patch("server.tools.executor.httpx.AsyncClient", return_value=mock_http):
        result = await execute_tool(tool, {}, PROJECT_A, pool, dry_run=True)

    assert result.status == "timeout"
