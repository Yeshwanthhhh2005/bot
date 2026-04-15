"""
SSRF protection — block webhook/outbound requests to private & reserved IP ranges.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import HTTPException

_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "[::1]", "metadata.google.internal"}


def validate_outbound_url(url: str) -> None:
    """Raise HTTP 400 if the URL targets a private/reserved IP or blocked host.
    Call this BEFORE making any outbound HTTP request to a user-provided URL.
    """
    try:
        parsed = urlparse(url)
    except Exception:
        raise HTTPException(400, detail="Invalid webhook URL")

    if not parsed.scheme or parsed.scheme not in ("http", "https"):
        raise HTTPException(400, detail="Webhook URL must use http or https")

    hostname = parsed.hostname or ""
    if not hostname:
        raise HTTPException(400, detail="Webhook URL must include a hostname")

    # Block known dangerous hostnames
    if hostname.lower() in _BLOCKED_HOSTS:
        raise HTTPException(400, detail="Webhook URL targets a blocked host")

    # Block cloud metadata endpoints
    if hostname.startswith("169.254.") or hostname == "metadata.google.internal":
        raise HTTPException(400, detail="Webhook URL targets a reserved address")

    # Resolve DNS and check if it points to a private IP
    try:
        resolved = socket.getaddrinfo(hostname, None)
        for _, _, _, _, addr_tuple in resolved:
            ip = ipaddress.ip_address(addr_tuple[0])
            if ip.is_private or ip.is_reserved or ip.is_loopback or ip.is_link_local:
                raise HTTPException(
                    400,
                    detail=f"Webhook URL resolves to a private/reserved IP ({ip}). "
                           "Use a publicly routable address.",
                )
    except socket.gaierror:
        raise HTTPException(400, detail=f"Could not resolve webhook hostname: {hostname}")
    except HTTPException:
        raise
    except Exception:
        pass  # non-fatal: allow through if resolution is ambiguous
