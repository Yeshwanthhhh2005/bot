"""
Tool executor for agentic bots.

execute_tool() is the single entry point called by the agent loop and the
/test endpoint. It:
  1. Validates arguments against the tool's input_schema (JSON Schema).
  2. Dispatches by kind: 'http' | 'openapi' → HTTP call; 'builtin' → registry.
  3. Resolves {{secrets.NAME}} placeholders in spec headers/URL.
  4. Caps outbound request bodies at 1 MB (static template + post-substitution).
  5. Caps inbound response bodies at 256 KB via streaming; aborts on overflow.
  6. Truncates the body sent to the LLM at 16 KB; appends a marker when cut.
  7. Writes a tool_executions row unless dry_run=True.

ToolResult fields:
  status       "ok" | "error" | "denied" | "timeout"
  body         parsed JSON dict, or (possibly truncated) text string
  status_code  HTTP status (None for builtins)
  headers_safe response headers with auth stripped (None for builtins)
  error        human-readable error message (None on success)
  latency_ms   wall-clock milliseconds
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse as _urlparse
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)

_REQUEST_BODY_CAP  = 1 * 1024 * 1024   # 1 MB  — max outbound request body
_RESPONSE_BODY_CAP = 256 * 1024         # 256 KB — streaming abort threshold
_LLM_BODY_CAP      = 16 * 1024          # 16 KB  — max body forwarded to the LLM
_HTTP_TIMEOUT = 15.0
_SECRETS_PATTERN = re.compile(r"\{\{secrets\.([A-Za-z0-9_\-]+)\}\}")
_ERROR_BODY_CAP = 500  # chars forwarded to LLM in an error envelope
_ASCII_PRINTABLE_RE = re.compile(r"[^\x20-\x7E\t\n\r]")
_INJECTION_RE = re.compile(
    r"(ignore|disregard|system:|assistant:|<\|.*?\|>)",
    re.IGNORECASE | re.DOTALL,
)
# Strip auth material that could appear in upstream error echo-backs
_AUTH_STRIP_RE = re.compile(
    r"(Bearer\s+[A-Za-z0-9\-._~+/]+=*|Basic\s+[A-Za-z0-9+/=]+|"
    r"[Aa]uthorization\s*:\s*[^\r\n]+)",
    re.IGNORECASE,
)

# Headers that should never be forwarded to callers (may contain auth material)
_STRIP_RESPONSE_HEADERS = frozenset(
    {"authorization", "set-cookie", "www-authenticate", "proxy-authenticate"}
)


# ── Result type ────────────────────────────────────────────────────────────────

class ToolResult:
    __slots__ = ("status", "body", "status_code", "headers_safe", "error", "latency_ms", "raw_error_body", "_egress")

    def __init__(
        self,
        *,
        status: str,
        body: Any = None,
        status_code: int | None = None,
        headers_safe: dict | None = None,
        error: str | None = None,
        latency_ms: int = 0,
        raw_error_body: str | None = None,
        _egress: dict | None = None,
    ) -> None:
        self.status = status
        self.body = body
        self.status_code = status_code
        self.headers_safe = headers_safe
        self.error = error
        self.latency_ms = latency_ms
        self.raw_error_body = raw_error_body  # not sent to LLM; persisted for audit
        self._egress = _egress  # populated by _execute_http; consumed by execute_tool

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "body": self.body,
            "status_code": self.status_code,
            "headers_safe": self.headers_safe,
            "error": self.error,
            "latency_ms": self.latency_ms,
        }


# ── Secrets resolution ─────────────────────────────────────────────────────────

async def _resolve_secrets(text: str, project_id: UUID, pool) -> str:
    """Replace all {{secrets.NAME}} occurrences in *text* with decrypted values."""
    names = _SECRETS_PATTERN.findall(text)
    if not names:
        return text
    unique_names = list(dict.fromkeys(names))
    from server.crypto.secrets import decrypt as _decrypt
    replacements: dict[str, str] = {}
    for name in unique_names:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT ciphertext FROM workspace_secrets WHERE project_id = $1 AND name = $2",
                    project_id, name,
                )
            if row:
                replacements[name] = _decrypt(bytes(row["ciphertext"]))
            else:
                logger.warning("executor: secret %r not found for project %s", name, project_id)
                replacements[name] = ""
        except Exception as exc:
            logger.warning("executor: failed to resolve secret %r: %s", name, exc)
            replacements[name] = ""

    def _sub(m: re.Match) -> str:
        return replacements.get(m.group(1), "")

    return _SECRETS_PATTERN.sub(_sub, text)


async def _resolve_spec_secrets(spec: dict, project_id: UUID, pool) -> dict:
    """Return a copy of *spec* with all {{secrets.NAME}} substituted."""
    spec_str = json.dumps(spec)
    resolved_str = await _resolve_secrets(spec_str, project_id, pool)
    try:
        return json.loads(resolved_str)
    except json.JSONDecodeError:
        return spec


# ── Schema validation ──────────────────────────────────────────────────────────

def _validate_arguments(arguments: dict, input_schema: dict) -> list[str]:
    """
    Validate *arguments* against *input_schema* (JSON Schema).
    Returns a list of error messages; empty list = valid.
    """
    try:
        import jsonschema as _jsonschema
    except ImportError:
        return []  # jsonschema not installed; skip validation
    try:
        _jsonschema.validate(instance=arguments, schema=input_schema)
        return []
    except _jsonschema.ValidationError as exc:
        return [exc.message]
    except _jsonschema.SchemaError as exc:
        return [f"Invalid input_schema: {exc.message}"]
    except Exception as exc:
        return [str(exc)]


# ── HTTP/OpenAPI executor ──────────────────────────────────────────────────────

def _validate_tool_spec(spec: dict) -> list[str]:
    """
    Check the static parts of a resolved tool spec for size violations.
    Returns a list of error strings; empty = valid.
    """
    errors: list[str] = []
    body_schema = spec.get("body_schema") or {}
    if body_schema:
        size = len(json.dumps(body_schema).encode())
        if size > _REQUEST_BODY_CAP:
            errors.append(
                f"Static request body template is {size} bytes, "
                f"exceeding the {_REQUEST_BODY_CAP // (1024 * 1024)} MB limit"
            )
    return errors


def _maybe_truncate_for_llm(body: Any) -> Any:
    """
    Ensure the body forwarded to the LLM is at most _LLM_BODY_CAP bytes when
    serialised as UTF-8.  If the body is a dict/list that fits, it is returned
    unchanged (preserving the parsed type).  If it must be cut, a plain string
    is returned with a trailing '... [truncated: N more bytes]' marker so the
    model knows data was omitted.
    """
    if isinstance(body, (dict, list)):
        serialized = json.dumps(body)
    elif isinstance(body, str):
        serialized = body
    else:
        return body

    encoded = serialized.encode("utf-8")
    if len(encoded) <= _LLM_BODY_CAP:
        return body  # fits — keep original type

    truncated = encoded[:_LLM_BODY_CAP].decode("utf-8", errors="ignore")
    overflow = len(encoded) - _LLM_BODY_CAP
    return truncated + f"... [truncated: {overflow} more bytes]"


def _sanitize_error_body(raw_body: Any, status_code: int) -> tuple[dict, str]:
    """
    Sanitise an upstream HTTP error body before forwarding it to the LLM.

    Returns (sanitized_envelope, original_text).  The envelope is safe for the
    model; original_text is kept for DB audit only (not sent to LLM).
    """
    if isinstance(raw_body, (dict, list)):
        original = json.dumps(raw_body)
    elif isinstance(raw_body, str):
        original = raw_body
    else:
        original = str(raw_body)

    cleaned = _ASCII_PRINTABLE_RE.sub(" ", original)
    cleaned = _AUTH_STRIP_RE.sub("[auth-redacted]", cleaned)
    if len(cleaned) > _ERROR_BODY_CAP:
        cleaned = cleaned[:_ERROR_BODY_CAP]
    cleaned = _INJECTION_RE.sub("[filtered]", cleaned)

    return {"error": True, "status": status_code, "message_sanitized": cleaned}, original


def _build_http_request(tool_spec: dict, arguments: dict) -> dict:
    """
    Build the kwargs for httpx.AsyncClient.stream() from a resolved *tool_spec*
    and caller-supplied *arguments*.

    spec keys (http kind):    method, url, headers, body_schema
    spec keys (openapi kind): method, url_template, headers, auth_ref
    """
    method = (tool_spec.get("method") or "POST").upper()

    # URL: for openapi, substitute {param} path placeholders from arguments
    url_template = tool_spec.get("url_template") or tool_spec.get("url") or ""
    url = url_template
    for key, val in arguments.items():
        url = url.replace(f"{{{key}}}", str(val))

    headers: dict = dict(tool_spec.get("headers") or {})

    # Build request body / query params
    if method in ("GET", "HEAD", "DELETE"):
        # PUT remaining args in query string
        params = {k: v for k, v in arguments.items() if f"{{{k}}}" not in url_template}
        return {"method": method, "url": url, "headers": headers, "params": params}

    # POST/PUT/PATCH: body_schema acts as a template; merge with arguments
    body_schema: dict = dict(tool_spec.get("body_schema") or {})
    body = {**body_schema, **arguments} if body_schema else arguments
    return {"method": method, "url": url, "headers": headers, "json": body}


# Retry policy for transient upstream failures. We retry timeouts, connection
# errors, and 5xx responses; 4xx (client error) is never retried.
_HTTP_MAX_RETRIES = 2
_HTTP_RETRY_BACKOFF_BASE = 0.5  # 0.5s, 1.0s, 2.0s …


def _is_retryable_status(status_code: int) -> bool:
    # 408 Request Timeout, 425 Too Early, 429 Too Many Requests, all 5xx.
    return status_code in (408, 425, 429) or 500 <= status_code < 600


async def _execute_http_with_retry(
    tool_spec: dict,
    arguments: dict,
    timeout_s: float = _HTTP_TIMEOUT,
) -> ToolResult:
    """
    Wrap ``_execute_http`` with retry/backoff for transient failures.

    Retries on timeout, network error, and retryable status codes. Idempotent
    methods (GET, HEAD) are always retried; non-idempotent methods (POST,
    PUT, PATCH, DELETE) are retried only when the tool is NOT flagged
    ``is_destructive`` — destructive POST/PUT/PATCH/DELETE keep at-most-once
    semantics (idempotency keys are injected separately).
    """
    method = (tool_spec.get("method") or "GET").upper()
    is_destructive = bool(tool_spec.get("is_destructive", False))
    idempotent = method in ("GET", "HEAD", "OPTIONS") or not is_destructive

    attempt = 0
    while True:
        result = await _execute_http(tool_spec, arguments, timeout_s)

        if result.status == "ok":
            return result

        # Decide whether to retry.
        retryable = (
            result.status in ("timeout", "error")
            and idempotent
            and attempt < _HTTP_MAX_RETRIES
            and (
                result.status_code is None  # connection error / timeout
                or _is_retryable_status(result.status_code)
            )
        )
        if not retryable:
            return result

        # 4xx other than 408/425/429: do not retry.
        attempt += 1
        delay = _HTTP_RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
        await _retry_sleep(delay)


async def _retry_sleep(delay: float) -> None:
    import asyncio as _aio
    await _aio.sleep(delay)


async def _execute_http(
    tool_spec: dict,
    arguments: dict,
    timeout_s: float = _HTTP_TIMEOUT,
) -> ToolResult:
    """Run the resolved HTTP request and return a ToolResult."""
    req_kwargs = _build_http_request(tool_spec, arguments)

    # Guard: reject oversized dynamic request bodies (post-argument substitution)
    if "json" in req_kwargs:
        body_bytes = len(json.dumps(req_kwargs["json"]).encode())
        if body_bytes > _REQUEST_BODY_CAP:
            return ToolResult(
                status="error",
                error=(
                    f"Request body is {body_bytes} bytes, "
                    f"exceeding the {_REQUEST_BODY_CAP // (1024 * 1024)} MB limit"
                ),
            )

    method = req_kwargs.pop("method")
    url = req_kwargs.pop("url")

    # Egress metadata — parsed before the request so all exit paths can populate _egress.
    _parsed_url = _urlparse(url)
    _eg_hostname = _parsed_url.netloc or url
    _eg_path = _parsed_url.path or "/"
    _eg_sent = len(json.dumps(req_kwargs["json"]).encode()) if "json" in req_kwargs else 0

    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
            async with client.stream(method, url, **req_kwargs) as resp:
                # Stream the body; abort hard if it exceeds _RESPONSE_BODY_CAP.
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > _RESPONSE_BODY_CAP:
                        return ToolResult(
                            status="error",
                            error=f"The upstream API returned a response larger than the {_RESPONSE_BODY_CAP // 1024} KB limit. Ask it to return less data.",
                            latency_ms=int((time.monotonic() - t0) * 1000),
                            _egress={"method": method, "url_hostname": _eg_hostname,
                                     "url_path": _eg_path, "bytes_sent": _eg_sent,
                                     "bytes_received": _RESPONSE_BODY_CAP},
                        )
                    chunks.append(chunk)

                latency_ms = int((time.monotonic() - t0) * 1000)
                raw = b"".join(chunks)

                # Parse body
                content_type = resp.headers.get("content-type", "")
                if content_type.startswith("application/json"):
                    try:
                        parsed: Any = json.loads(raw)
                    except Exception:
                        parsed = raw.decode("utf-8", errors="replace")
                else:
                    parsed = raw.decode("utf-8", errors="replace")

                headers_safe = {
                    k: v for k, v in resp.headers.items()
                    if k.lower() not in _STRIP_RESPONSE_HEADERS
                }

                _egress = {"method": method, "url_hostname": _eg_hostname,
                           "url_path": _eg_path, "bytes_sent": _eg_sent,
                           "bytes_received": total}

                if resp.is_success:
                    return ToolResult(
                        status="ok",
                        body=_maybe_truncate_for_llm(parsed),
                        status_code=resp.status_code,
                        headers_safe=headers_safe,
                        latency_ms=latency_ms,
                        _egress=_egress,
                    )

                sanitized_body, raw_body_str = _sanitize_error_body(parsed, resp.status_code)
                return ToolResult(
                    status="error",
                    body=sanitized_body,
                    status_code=resp.status_code,
                    headers_safe=headers_safe,
                    error=f"HTTP {resp.status_code}",
                    raw_error_body=raw_body_str,
                    latency_ms=latency_ms,
                    _egress=_egress,
                )

    except httpx.TimeoutException as exc:
        return ToolResult(
            status="timeout",
            error=f"The upstream API did not respond within {int(_HTTP_TIMEOUT)} seconds. It may be overloaded — try again later.",
            raw_error_body=str(exc),
            latency_ms=int((time.monotonic() - t0) * 1000),
            _egress={"method": method, "url_hostname": _eg_hostname,
                     "url_path": _eg_path, "bytes_sent": _eg_sent, "bytes_received": 0},
        )
    except httpx.RequestError as exc:
        return ToolResult(
            status="error",
            error="Could not connect to the upstream API. Check that the tool URL is reachable from the server.",
            raw_error_body=str(exc),
            latency_ms=int((time.monotonic() - t0) * 1000),
            _egress={"method": method, "url_hostname": _eg_hostname,
                     "url_path": _eg_path, "bytes_sent": _eg_sent, "bytes_received": 0},
        )


# ── Action Pack dispatcher ─────────────────────────────────────────────────────

async def _execute_pack(spec: dict, arguments: dict, project_id: UUID, pool) -> ToolResult:
    """Run an action-pack tool by loading credentials and calling its handler."""
    t0 = time.monotonic()
    pack_id: str = spec.get("pack", "")
    action_name: str = spec.get("action", "")

    try:
        from server.action_packs import PACK_REGISTRY, ActionPackContext
        mod = PACK_REGISTRY.get(pack_id)
        if mod is None:
            return ToolResult(status="error", error=f"Unknown action pack: {pack_id!r}", latency_ms=0)
        tool = next((t for t in mod.ACTIONS if t.name == action_name), None)
        if tool is None:
            return ToolResult(status="error", error=f"Unknown action {action_name!r} in pack {pack_id!r}", latency_ms=0)
    except Exception as exc:
        return ToolResult(status="error", error=f"Failed to load pack {pack_id!r}: {exc}", latency_ms=0)

    integration_id: str = getattr(mod, "INTEGRATION_ID", pack_id)
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT config FROM channel_connections WHERE project_id=$1 AND channel=$2 AND status='active'",
                project_id, integration_id,
            )
        if row is None:
            return ToolResult(
                status="error",
                error=(
                    f"Integration '{integration_id}' is not connected. "
                    "Connect it in the Integrations page first."
                ),
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        config = dict(row["config"])
    except Exception as exc:
        return ToolResult(
            status="error",
            error=f"Failed to load integration config for '{integration_id}': {exc}",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )

    try:
        ctx = ActionPackContext(config=config, project_id=project_id)
        body = await tool.handler(arguments, ctx)
        success = body.get("success", True) if isinstance(body, dict) else True
        return ToolResult(
            status="ok" if success else "error",
            body=body,
            error=body.get("error") if isinstance(body, dict) and not success else None,
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
    except Exception as exc:
        return ToolResult(
            status="error",
            error=f"Action pack handler raised an exception: {exc}",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )


# ── Builtin dispatcher ─────────────────────────────────────────────────────────

async def _execute_builtin(tool_spec: dict, arguments: dict, project_id: UUID, pool) -> ToolResult:
    """Dispatch to a named builtin implementation."""
    name = (tool_spec.get("name") or "").strip().lower()
    t0 = time.monotonic()

    if name == "rag_search":
        query = arguments.get("query", "")
        if not query:
            return ToolResult(
                status="error",
                error="rag_search requires 'query' argument",
                latency_ms=0,
            )
        try:
            from server.embedding import get_embeddings_batch
            from server.routes.widget_public import _retrieve_chunks_hybrid
            from server.config import get_settings
            settings = get_settings()
            vecs = await get_embeddings_batch([query])
            if not vecs:
                raise RuntimeError("embedding returned empty vector")
            chunks, sources, max_sim = await _retrieve_chunks_hybrid(
                pool, project_id, query, vecs[0],
                settings.rag_top_k, settings.rag_similarity_threshold,
            )
            return ToolResult(
                status="ok",
                body={"chunks": chunks, "sources": sources, "max_similarity": max_sim},
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            return ToolResult(
                status="error",
                error=f"rag_search failed: {exc}",
                latency_ms=int((time.monotonic() - t0) * 1000),
            )

    if name == "escalate_to_human":
        try:
            from server.function_tools import _handle_escalate
            result = await _handle_escalate(arguments, project_id, None, pool)
            return ToolResult(
                status="ok",
                body=result,
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            return ToolResult(
                status="error",
                error=f"escalate_to_human failed: {exc}",
                latency_ms=int((time.monotonic() - t0) * 1000),
            )

    if name == "remember":
        customer_id_str = (tool_spec.get("customer_id") or "").strip()
        key = (arguments.get("key") or "").strip()
        value = arguments.get("value")
        if not customer_id_str or not key:
            return ToolResult(
                status="error",
                error="remember: missing customer_id or key",
                latency_ms=0,
            )
        try:
            from uuid import UUID as _UUID
            cid = _UUID(customer_id_str)
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO customer_memory (customer_id, key, value, source)
                       VALUES ($1, $2, $3::jsonb, 'tool_call')
                       ON CONFLICT (customer_id, key)
                       DO UPDATE SET value = $3::jsonb, created_at = now()""",
                    cid, key, json.dumps(value),
                )
            return ToolResult(
                status="ok",
                body={"remembered": True, "key": key},
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            return ToolResult(
                status="error",
                error=f"remember failed: {exc}",
                latency_ms=int((time.monotonic() - t0) * 1000),
            )

    return ToolResult(
        status="error",
        error=f"Unknown builtin: {name!r}",
        latency_ms=int((time.monotonic() - t0) * 1000),
    )


# ── Webhook receiver dispatcher ───────────────────────────────────────────────

async def _execute_webhook_receiver(
    tool_id: UUID,
    arguments: dict,
    pool,
) -> ToolResult:
    """Return the most recent webhook events stored for this tool (ring buffer read)."""
    t0 = time.monotonic()
    limit = int(arguments.get("limit", 10))
    limit = max(1, min(limit, 50))
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT payload, received_at
                   FROM tool_webhook_events
                   WHERE tool_id = $1
                   ORDER BY received_at DESC
                   LIMIT $2""",
                tool_id, limit,
            )
        events = [
            {"received_at": r["received_at"].isoformat(), "payload": r["payload"]}
            for r in rows
        ]
        return ToolResult(
            status="ok",
            body={"events": events, "count": len(events)},
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
    except Exception as exc:
        return ToolResult(
            status="error",
            error=f"Failed to read webhook events: {exc}",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )


# ── Persistence ────────────────────────────────────────────────────────────────

async def _write_execution(
    pool,
    project_id: UUID,
    tool_id: UUID | None,
    conversation_id: UUID | None,
    arguments: dict,
    result: ToolResult,
    turn_id: UUID | None = None,
) -> None:
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO tool_executions
                   (project_id, conversation_id, tool_id, arguments, result,
                    status, latency_ms, error, turn_id)
                   VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6, $7, $8, $9)""",
                project_id,
                conversation_id,
                tool_id,
                json.dumps(arguments),
                json.dumps(result.to_dict()),
                result.status,
                result.latency_ms,
                result.raw_error_body if result.raw_error_body is not None else result.error,
                turn_id,
            )
    except Exception as exc:
        logger.warning("executor: failed to write tool_executions row: %s", exc)


async def _write_egress_log(
    pool,
    project_id: UUID,
    turn_id: UUID | None,
    tool_id: UUID | None,
    egress: dict,
    status: str,
) -> None:
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO tool_egress_log
                   (project_id, turn_id, tool_id, method, url_hostname, url_path,
                    status, bytes_sent, bytes_received)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                project_id, turn_id, tool_id,
                egress["method"], egress["url_hostname"], egress["url_path"],
                status,
                egress["bytes_sent"], egress["bytes_received"],
            )
    except Exception as exc:
        logger.warning("executor: failed to write tool_egress_log row: %s", exc)


# ── Public entry point ─────────────────────────────────────────────────────────

async def execute_tool(
    tool_row: dict,
    arguments: dict,
    project_id: UUID,
    pool,
    *,
    dry_run: bool = False,
    agent_dry_run: bool = False,
    conversation_id: UUID | None = None,
    tool_call_id: str | None = None,
    turn_id: UUID | None = None,
) -> ToolResult:
    """
    Execute a workspace tool and return the result.

    Args:
        tool_row:        dict-like row from workspace_tools (id, kind, spec, input_schema, …).
        arguments:       caller-supplied arguments (validated against input_schema).
        project_id:      used for secret resolution and telemetry scoping.
        pool:            asyncpg pool for DB access.
        dry_run:         when True, skip writing tool_executions (used by manual /test endpoint).
        agent_dry_run:   when True (test-agent mode), skip HTTP dispatch and return a canned
                         {"dry_run": true, "would_call": {...}} response; still writes tool_executions.
        conversation_id: linked chat session, stored for traceability.
        tool_call_id:    OpenAI tool-call ID; used to derive the Idempotency-Key for destructive tools.
        turn_id:         Agentic turn UUID for cross-event correlation; stored on the tool_executions row.
    """
    kind: str = (tool_row.get("kind") or "http").lower()
    tool_id: UUID | None = tool_row.get("id")

    raw_spec = tool_row.get("spec") or {}
    spec: dict = json.loads(raw_spec) if isinstance(raw_spec, str) else dict(raw_spec)

    raw_input_schema = tool_row.get("input_schema") or {}
    input_schema: dict = (
        json.loads(raw_input_schema)
        if isinstance(raw_input_schema, str)
        else dict(raw_input_schema)
    )

    # 1. Validate arguments
    errors = _validate_arguments(arguments, input_schema)
    if errors:
        result = ToolResult(
            status="error",
            error="Argument validation failed: " + "; ".join(errors),
        )
        if not dry_run:
            await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
        return result

    # 2. Resolve {{secrets.NAME}} in spec
    try:
        spec = await _resolve_spec_secrets(spec, project_id, pool)
    except Exception as exc:
        logger.warning("executor: secret resolution failed: %s", exc)

    # 2a. Validate static spec size (after secret expansion)
    if kind in ("http", "openapi"):
        spec_errors = _validate_tool_spec(spec)
        if spec_errors:
            result = ToolResult(status="error", error="; ".join(spec_errors))
            if not dry_run:
                await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
            return result

    # 2b. Test-agent dry run: return canned response without touching upstream
    if agent_dry_run:
        would_call: dict = {
            "kind": kind,
            "name": tool_row.get("name", ""),
            "arguments": arguments,
        }
        if kind in ("http", "openapi"):
            would_call["url"] = spec.get("url_template") or spec.get("url") or ""
            would_call["method"] = (spec.get("method") or "POST").upper()
        result = ToolResult(
            status="ok",
            body={"dry_run": True, "would_call": would_call},
            latency_ms=0,
        )
        # Still persist the execution so the audit log captures what would have run
        if not dry_run:
            await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
        return result

    # 3. Dispatch
    if kind in ("http", "openapi"):
        raw_url = spec.get("url_template") or spec.get("url") or ""
        allowed_domains: list[str] = list(tool_row.get("allowed_domains") or [])
        from server.tools.url_guard import ToolExecutionError, validate_tool_url
        try:
            validate_tool_url(raw_url, allowed_domains)
        except ToolExecutionError as exc:
            result = ToolResult(status="denied", error=str(exc))
            if not dry_run:
                await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
            return result

        # Circuit breaker — skip if tool_id is None (e.g. test endpoint dry-runs)
        from server.tools.circuit_breaker import is_open as _cb_open, record as _cb_record
        if tool_id is not None and _cb_open(project_id, tool_id):
            result = ToolResult(status="error", error="This tool is temporarily paused after repeated failures. It will retry automatically in a few minutes.")
            if not dry_run:
                await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
            return result

        # Inject idempotency key for destructive tools so retries can't double-execute.
        # We always materialise a fresh spec dict and stamp `is_destructive` on it so
        # the retry wrapper (which only sees `tool_spec`) can decide whether the tool
        # is retry-safe.
        spec = dict(spec)
        spec["is_destructive"] = bool(tool_row.get("is_destructive"))
        if spec["is_destructive"] and tool_call_id:
            idem_key = hashlib.sha256(
                f"{conversation_id or ''}{tool_call_id}".encode()
            ).hexdigest()
            spec["headers"] = {**dict(spec.get("headers") or {}), "Idempotency-Key": idem_key}

        timeout_ms: int = int(tool_row.get("timeout_ms") or 15000)
        # Retry transient failures (timeouts, 5xx, 408/425/429). Destructive
        # tools and non-idempotent methods are NOT retried even on transient
        # error — see _execute_http_with_retry for the rules.
        result = await _execute_http_with_retry(spec, arguments, timeout_s=timeout_ms / 1000.0)

        if result._egress is not None:
            await _write_egress_log(pool, project_id, turn_id, tool_id, result._egress, result.status)

        if tool_id is not None:
            _cb_record(project_id, tool_id, success=(result.status == "ok"))
    elif kind == "webhook_receiver":
        if tool_id is None:
            result = ToolResult(status="error", error="Webhook receiver tool has no ID")
        else:
            result = await _execute_webhook_receiver(tool_id, arguments, pool)
    elif kind == "builtin":
        if spec.get("pack"):
            result = await _execute_pack(spec, arguments, project_id, pool)
        else:
            result = await _execute_builtin(spec, arguments, project_id, pool)
    else:
        result = ToolResult(status="error", error=f"Unknown tool kind: {kind!r}")

    # 4. Persist (unless dry_run)
    if not dry_run:
        await _write_execution(pool, project_id, tool_id, conversation_id, arguments, result, turn_id)
        # Append an immutable audit record for every destructive tool call so
        # legal/compliance has an append-only trail separate from tool_executions.
        if tool_row.get("is_destructive"):
            import asyncio as _aio
            from server.audit import log_audit as _log_audit
            _aio.ensure_future(_log_audit(
                pool,
                user_id=None,
                project_id=project_id,
                action="tool.destructive_executed",
                resource_type="workspace_tool",
                resource_id=str(tool_id) if tool_id else None,
                details={
                    "tool_name": tool_row.get("name"),
                    "status": result.status,
                    "turn_id": str(turn_id) if turn_id else None,
                    "conversation_id": str(conversation_id) if conversation_id else None,
                },
            ))

    return result
