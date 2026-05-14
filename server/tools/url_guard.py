"""
SSRF guard for workspace tool HTTP calls.

validate_tool_url() must be called before every outbound HTTP request made on
behalf of a workspace tool to prevent Server-Side Request Forgery.

Security note — TOCTOU window: this module validates the URL via
socket.getaddrinfo() before the request is issued, but the actual httpx call
performs its own DNS resolution.  A DNS rebinding attack that swaps the record
between our check and the connect() could bypass the guard.  Fully closing that
window requires a custom httpx transport that pins the socket to the addresses
returned here; we accept this residual risk in exchange for simpler code.  The
check still blocks the overwhelming majority of SSRF vectors: direct IP URLs,
all hostnames in the hardcoded blocklist, and any name that resolves to
RFC 1918 / loopback / link-local space at check time.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

# ── Private network ranges ────────────────────────────────────────────────────

_RFC1918_V4 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_LOOPBACK_V4 = ipaddress.ip_network("127.0.0.0/8")
_LINK_LOCAL_V4 = ipaddress.ip_network("169.254.0.0/16")

_LOOPBACK_V6 = ipaddress.ip_network("::1/128")
_LINK_LOCAL_V6 = ipaddress.ip_network("fe80::/10")
_UNIQUE_LOCAL_V6 = ipaddress.ip_network("fc00::/7")

# ── Hostname blocklist ────────────────────────────────────────────────────────

_HOSTNAME_BLOCKLIST: frozenset[str] = frozenset({
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
    "localhost",
    "0.0.0.0",
})


# ── Public API ────────────────────────────────────────────────────────────────

class ToolExecutionError(Exception):
    """Raised when an outbound tool URL is disallowed by the SSRF guard."""


def validate_tool_url(url: str, allowed_domains: list[str] | None = None) -> None:
    """
    Validate *url* before issuing an outbound HTTP call on behalf of a tool.

    Raises ToolExecutionError if:
      - scheme is not http or https
      - hostname is in the hardcoded blocklist
      - any address returned by DNS resolves to a private/loopback/link-local range
      - allowed_domains is non-empty and hostname does not suffix-match any entry

    Args:
        url:             Full URL as it appears in the (secrets-resolved) tool spec.
        allowed_domains: Optional per-tool domain allowlist stored in workspace_tools.
                         Suffix match: "example.com" matches "api.example.com".
    """
    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise ToolExecutionError(f"Malformed URL: {exc}") from exc

    if parsed.scheme not in ("http", "https"):
        raise ToolExecutionError(
            f"Disallowed URL scheme {parsed.scheme!r}; only http and https are permitted"
        )

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ToolExecutionError("URL contains no hostname")

    if hostname in _HOSTNAME_BLOCKLIST:
        raise ToolExecutionError(f"Hostname {hostname!r} is explicitly blocked")

    # Resolve DNS and check every returned address.
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ToolExecutionError(
            f"DNS resolution failed for {hostname!r}: {exc}"
        ) from exc

    if not addr_infos:
        raise ToolExecutionError(f"DNS returned no addresses for {hostname!r}")

    for _family, _type, _proto, _canon, sockaddr in addr_infos:
        ip_str = sockaddr[0]
        if _is_private_ip(ip_str):
            raise ToolExecutionError(
                f"URL resolves to a private/reserved address ({ip_str}); "
                "SSRF to internal infrastructure is not permitted"
            )

    # Domain allowlist (suffix match on eTLD+1).
    if allowed_domains:
        if not any(_matches_domain(hostname, d) for d in allowed_domains):
            raise ToolExecutionError(
                f"Hostname {hostname!r} is not in the tool's allowed domains list"
            )


# ── Helpers ───────────────────────────────────────────────────────────────────

_MULTICAST_V6 = ipaddress.ip_network("ff00::/8")


def _is_private_ip(addr: str) -> bool:
    """Return True if *addr* falls in any RFC 1918 / loopback / link-local range."""
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return True  # unparseable — treat as unsafe

    # Unwrap IPv4-mapped IPv6 (e.g. ::ffff:127.0.0.1) before checking
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if isinstance(ip, ipaddress.IPv4Address):
        return (
            any(ip in net for net in _RFC1918_V4)
            or ip in _LOOPBACK_V4
            or ip in _LINK_LOCAL_V4
        )
    # IPv6: also block multicast (ff00::/8)
    return (
        ip in _LOOPBACK_V6
        or ip in _LINK_LOCAL_V6
        or ip in _UNIQUE_LOCAL_V6
        or ip in _MULTICAST_V6
    )


def _matches_domain(hostname: str, pattern: str) -> bool:
    """
    Return True if *hostname* matches *pattern* (exact or suffix).

    Pattern may be prefixed with '*.' or '.'; both are treated as suffix.
    Examples:
        _matches_domain("api.example.com", "example.com")  → True
        _matches_domain("api.example.com", "*.example.com") → True
        _matches_domain("example.com.evil.com", "example.com") → False
    """
    pattern = pattern.lower().lstrip("*").lstrip(".")
    hostname = hostname.lower()
    return hostname == pattern or hostname.endswith("." + pattern)
