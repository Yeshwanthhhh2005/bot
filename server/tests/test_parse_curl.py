"""
Unit tests for the curl command parser — no DB or HTTP calls.
"""
from __future__ import annotations

import pytest

from server.tools.parse_curl import parse_curl


def test_get_with_query_params():
    cmd = "curl 'https://api.example.com/users?page=1&active=true'"
    r = parse_curl(cmd)
    assert r["name"] == "get_users"
    assert r["kind"] == "http"
    assert r["spec"]["method"] == "GET"
    assert r["spec"]["url_template"] == "https://api.example.com/users"
    props = r["input_schema"]["properties"]
    assert props["page"]["type"] == "integer"
    assert props["active"]["type"] == "boolean"


def test_post_with_json_body():
    cmd = (
        'curl -X POST https://api.example.com/orders '
        '-H "Content-Type: application/json" '
        "-d '{\"customer_id\": 42, \"amount\": 9.99, \"notes\": \"rush\"}'"
    )
    r = parse_curl(cmd)
    assert r["spec"]["method"] == "POST"
    assert r["name"] == "post_orders"
    props = r["input_schema"]["properties"]
    assert props["customer_id"]["type"] == "integer"
    assert props["amount"]["type"] == "number"
    assert props["notes"]["type"] == "string"
    # Non-secret header preserved as-is
    assert r["spec"]["headers"]["Content-Type"] == "application/json"


def test_bearer_token_redacted():
    cmd = (
        "curl https://api.example.com/me "
        '-H "Authorization: Bearer sk-abc123xyz"'
    )
    r = parse_curl(cmd)
    auth = r["spec"]["headers"]["Authorization"]
    assert auth == "Bearer {{secrets.API_TOKEN}}"
    assert "sk-abc123xyz" not in auth


def test_basic_auth_flag_redacted():
    cmd = "curl -u alice:hunter2 https://api.example.com/data"
    r = parse_curl(cmd)
    assert r["spec"]["headers"]["Authorization"] == "Basic {{secrets.API_BASIC_AUTH}}"
    assert "hunter2" not in str(r["spec"])


def test_path_params_extracted_curly():
    cmd = "curl https://api.example.com/users/{user_id}/orders/{order_id}"
    r = parse_curl(cmd)
    props = r["input_schema"]["properties"]
    req = r["input_schema"]["required"]
    assert props["user_id"]["type"] == "string"
    assert props["order_id"]["type"] == "string"
    assert "user_id" in req
    assert "order_id" in req


def test_path_params_extracted_colon():
    cmd = "curl https://api.example.com/users/:id"
    r = parse_curl(cmd)
    # :id normalised to {id} in url_template
    assert "{id}" in r["spec"]["url_template"]
    assert "id" in r["input_schema"]["properties"]
    assert "id" in r["input_schema"]["required"]


def test_x_api_key_header_redacted():
    cmd = (
        "curl https://api.example.com/v1/data "
        '-H "X-API-Key: some-secret-key-value"'
    )
    r = parse_curl(cmd)
    hval = r["spec"]["headers"]["X-API-Key"]
    assert "{{secrets" in hval
    assert "some-secret-key-value" not in hval


def test_insecure_flag_ignored():
    cmd = "curl -k https://api.example.com/internal"
    r = parse_curl(cmd)
    assert r["spec"]["method"] == "GET"
    assert r["spec"]["url_template"] == "https://api.example.com/internal"
    assert "headers" not in r["spec"]


def test_no_url_raises():
    with pytest.raises(ValueError, match="No URL"):
        parse_curl("curl -H 'Content-Type: application/json'")


def test_backslash_continuation():
    cmd = (
        "curl -X POST \\\n"
        "  https://api.example.com/submit \\\n"
        "  -H 'Content-Type: application/json' \\\n"
        "  -d '{\"foo\": 1, \"enabled\": true}'"
    )
    r = parse_curl(cmd)
    assert r["spec"]["method"] == "POST"
    props = r["input_schema"]["properties"]
    assert props["foo"]["type"] == "integer"
    assert props["enabled"]["type"] == "boolean"


def test_form_encoded_body():
    cmd = "curl -X POST https://api.example.com/login -d 'username=alice&count=5'"
    r = parse_curl(cmd)
    props = r["input_schema"]["properties"]
    assert props["username"]["type"] == "string"
    assert props["count"]["type"] == "integer"


def test_flag_equals_syntax():
    cmd = "curl --request=DELETE https://api.example.com/items/1"
    r = parse_curl(cmd)
    assert r["spec"]["method"] == "DELETE"


def test_name_inferred_skips_version_segment():
    cmd = "curl https://api.example.com/api/v2/products"
    r = parse_curl(cmd)
    assert r["name"] == "get_products"


def test_implicit_post_when_data_provided():
    cmd = "curl https://api.example.com/hook -d '{\"event\": \"ping\"}'"
    r = parse_curl(cmd)
    assert r["spec"]["method"] == "POST"
