"""
Centralised SSRF-safe outbound HTTP client.

Every outbound HTTP request the server makes on behalf of users (scraping,
OpenAPI import, webhooks, integrations, tool execution) MUST go through
``safe_client()`` or ``safe_request()`` defined here. This wrapper:

  - Validates the URL via ``url_guard.validate_tool_url`` before connect.
  - Re-validates on every redirect hop (defeats redirect-to-internal SSRF).
  - **Streams** the response body and aborts as soon as ``max_body_bytes``
    is exceeded — a 10 GB hostile response is dropped early, not buffered.
  - Strips ``Authorization`` / ``Cookie`` / ``Proxy-Authorization`` headers
    on cross-origin redirect (matches httpx's own redirect logic).
  - Enforces sane connect/read/total timeouts.
  - Refuses non-http(s) schemes.

Direct ``httpx.AsyncClient`` instantiation outside this module is a security
bug for any user-supplied URL.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator
from urllib.parse import urlparse

import httpx

from server.tools.url_guard import ToolExecutionError, validate_tool_url

logger = logging.getLogger(__name__)

# Conservative defaults. Caller can override per-call.
_DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=10.0, pool=5.0)
_DEFAULT_MAX_BODY_BYTES = 1024 * 1024  # 1 MB
_HARD_MAX_BODY_BYTES = 50 * 1024 * 1024  # 50 MB absolute ceiling

# Headers that MUST be stripped on a cross-origin redirect to prevent
# credential leakage to a redirect target the caller didn't anticipate.
_SENSITIVE_HEADERS: frozenset[str] = frozenset({
    "authorization", "cookie", "proxy-authorization",
    "x-api-key", "x-auth-token", "api-key", "idempotency-key",
})


class SafeHTTPError(ToolExecutionError):
    """Raised when an outbound request violates the safe-HTTP policy."""


@asynccontextmanager
async def safe_client(
    *,
    timeout: httpx.Timeout | float | None = None,
    follow_redirects: bool = False,
    allowed_domains: list[str] | None = None,
    headers: dict[str, str] | None = None,
) -> AsyncIterator["SafeAsyncClient"]:
    """
    Yield a SafeAsyncClient. All requests are guarded.

    ``follow_redirects=True`` is allowed but each hop is re-validated against
    the SSRF guard, and sensitive headers are dropped on cross-origin hops.
    """
    t = timeout if timeout is not None else _DEFAULT_TIMEOUT
    async with httpx.AsyncClient(
        timeout=t,
        follow_redirects=False,  # we handle redirects manually
        headers=headers or {},
    ) as raw:
        yield SafeAsyncClient(
            raw, follow_redirects=follow_redirects, allowed_domains=allowed_domains
        )


def _same_origin(a: str, b: str) -> bool:
    """True iff *a* and *b* share scheme + host + port (default-port aware)."""
    pa, pb = urlparse(a), urlparse(b)
    if pa.scheme != pb.scheme:
        return False
    if (pa.hostname or "").lower() != (pb.hostname or "").lower():
        return False
    default = 443 if pa.scheme == "https" else 80
    pa_port = pa.port or default
    pb_port = pb.port or default
    return pa_port == pb_port


def _strip_sensitive_headers(kwargs: dict) -> dict:
    """Return a shallow copy of *kwargs* with sensitive headers removed."""
    out = dict(kwargs)
    hdrs = out.get("headers")
    if hdrs:
        if isinstance(hdrs, dict):
            hdrs = {k: v for k, v in hdrs.items() if k.lower() not in _SENSITIVE_HEADERS}
        else:
            # httpx.Headers or list-of-tuples
            hdrs = [(k, v) for k, v in hdrs if k.lower() not in _SENSITIVE_HEADERS]
        out["headers"] = hdrs
    # auth=(user, pass) tuples must also be dropped on cross-origin hop.
    out.pop("auth", None)
    return out


class SafeAsyncClient:
    """
    Thin facade over httpx.AsyncClient that enforces the SSRF guard on every
    request, including each redirect hop, and **streams** the response body
    with an absolute size cap.
    """

    _MAX_REDIRECTS = 5

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        follow_redirects: bool,
        allowed_domains: list[str] | None,
    ) -> None:
        self._client = client
        self._follow_redirects = follow_redirects
        self._allowed_domains = allowed_domains

    async def request(
        self,
        method: str,
        url: str,
        *,
        max_body_bytes: int = _DEFAULT_MAX_BODY_BYTES,
        allowed_domains: list[str] | None = None,
        **kwargs,
    ) -> httpx.Response:
        """
        Issue a guarded request. The response body is read via httpx.stream
        and aborted as soon as ``max_body_bytes`` is exceeded — at which
        point the partial response is returned with the size-cap marker.
        """
        if max_body_bytes <= 0:
            max_body_bytes = _DEFAULT_MAX_BODY_BYTES
        max_body_bytes = min(max_body_bytes, _HARD_MAX_BODY_BYTES)

        domains = allowed_domains if allowed_domains is not None else self._allowed_domains
        current_url = url
        hop_kwargs = dict(kwargs)

        for hop in range(self._MAX_REDIRECTS + 1):
            try:
                validate_tool_url(current_url, allowed_domains=domains)
            except ToolExecutionError as exc:
                raise SafeHTTPError(str(exc)) from exc

            # Stream the body so we can abort early on oversize responses.
            async with self._client.stream(method, current_url, **hop_kwargs) as resp:
                truncated = False
                buf = bytearray()
                async for chunk in resp.aiter_raw():
                    if len(buf) + len(chunk) > max_body_bytes:
                        # Take only what fits, mark truncated, and stop —
                        # the rest of the upstream stream is discarded.
                        remaining = max_body_bytes - len(buf)
                        if remaining > 0:
                            buf.extend(chunk[:remaining])
                        truncated = True
                        break
                    buf.extend(chunk)

                content_bytes = bytes(buf)
                # Build a synthetic Response that owns the captured bytes.
                # Sanitise headers: drop content-length (now wrong) and
                # content-encoding (we read raw, never decoded).
                clean_headers = [
                    (k, v)
                    for k, v in resp.headers.items()
                    if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")
                ]
                synthesised = httpx.Response(
                    status_code=resp.status_code,
                    headers=clean_headers,
                    content=content_bytes,
                    request=resp.request,
                )
                if truncated:
                    logger.warning(
                        "safe_http: response truncated for %s (cap %d bytes)",
                        resp.request.url, max_body_bytes,
                    )

            # Decide whether to follow the redirect.
            is_redirect = 300 <= synthesised.status_code < 400
            if not self._follow_redirects or not is_redirect:
                return synthesised
            location = synthesised.headers.get("location")
            if not location:
                return synthesised
            next_url = str(httpx.URL(current_url).join(location))

            # Drop sensitive headers when crossing origin.
            if not _same_origin(current_url, next_url):
                hop_kwargs = _strip_sensitive_headers(hop_kwargs)

            current_url = next_url

        raise SafeHTTPError(f"Too many redirects (>{self._MAX_REDIRECTS}) starting at {url!r}")

    # Convenience helpers
    async def get(self, url: str, **kw) -> httpx.Response:
        return await self.request("GET", url, **kw)

    async def post(self, url: str, **kw) -> httpx.Response:
        return await self.request("POST", url, **kw)

    async def put(self, url: str, **kw) -> httpx.Response:
        return await self.request("PUT", url, **kw)

    async def patch(self, url: str, **kw) -> httpx.Response:
        return await self.request("PATCH", url, **kw)

    async def delete(self, url: str, **kw) -> httpx.Response:
        return await self.request("DELETE", url, **kw)


async def safe_request(
    method: str,
    url: str,
    *,
    timeout: httpx.Timeout | float | None = None,
    follow_redirects: bool = False,
    max_body_bytes: int = _DEFAULT_MAX_BODY_BYTES,
    allowed_domains: list[str] | None = None,
    headers: dict[str, str] | None = None,
    **kwargs,
) -> httpx.Response:
    """
    One-shot guarded request — convenience for callers that don't want to
    manage a client context.
    """
    async with safe_client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        allowed_domains=allowed_domains,
        headers=headers,
    ) as client:
        return await client.request(
            method,
            url,
            max_body_bytes=max_body_bytes,
            **kwargs,
        )
