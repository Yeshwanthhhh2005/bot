"""Tests for server/tools/url_guard.py — SSRF guard."""
from __future__ import annotations

import socket
from unittest.mock import patch

import pytest

from server.tools.url_guard import ToolExecutionError, validate_tool_url


# ── Helpers ───────────────────────────────────────────────────────────────────

def _addr(ip: str, family: int = socket.AF_INET) -> list:
    """Build a minimal socket.getaddrinfo return value for a single address."""
    sockaddr = (ip, 0) if family == socket.AF_INET else (ip, 0, 0, 0)
    return [(family, socket.SOCK_STREAM, 0, "", sockaddr)]


_PUBLIC = _addr("93.184.216.34")  # example.com — a real public IP


# ── Scheme checks ─────────────────────────────────────────────────────────────

def test_non_http_scheme_blocked():
    with pytest.raises(ToolExecutionError, match="scheme"):
        validate_tool_url("ftp://example.com/file")


def test_file_scheme_blocked():
    with pytest.raises(ToolExecutionError, match="scheme"):
        validate_tool_url("file:///etc/passwd")


def test_javascript_scheme_blocked():
    with pytest.raises(ToolExecutionError, match="scheme"):
        validate_tool_url("javascript:alert(1)")


# ── Loopback ──────────────────────────────────────────────────────────────────

def test_loopback_127_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("127.0.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://127.0.0.1/api")


def test_loopback_127_0_0_2_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("127.0.0.2")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://127.0.0.2/api")


# ── RFC 1918 private ranges ───────────────────────────────────────────────────

def test_rfc1918_10_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("10.0.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://10.0.0.1/api")


def test_rfc1918_10_high_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("10.255.255.255")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://10.255.255.255/")


def test_rfc1918_172_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("172.16.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://172.16.0.1/data")


def test_rfc1918_172_31_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("172.31.255.254")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://172.31.255.254/")


def test_rfc1918_192_168_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("192.168.1.100")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://192.168.1.100/")


# ── Link-local (cloud metadata) ───────────────────────────────────────────────

def test_link_local_metadata_endpoint_blocked():
    """169.254.169.254 is the AWS/GCP/Azure instance metadata endpoint."""
    with patch("socket.getaddrinfo", return_value=_addr("169.254.169.254")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://169.254.169.254/latest/meta-data/")


def test_link_local_other_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("169.254.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://169.254.0.1/")


# ── Hardcoded hostname blocklist ──────────────────────────────────────────────

def test_metadata_google_internal_blocked():
    with pytest.raises(ToolExecutionError, match="blocked"):
        validate_tool_url("http://metadata.google.internal/computeMetadata/v1/")


def test_metadata_goog_blocked():
    with pytest.raises(ToolExecutionError, match="blocked"):
        validate_tool_url("http://metadata.goog/")


def test_instance_data_blocked():
    with pytest.raises(ToolExecutionError, match="blocked"):
        validate_tool_url("http://instance-data/latest/")


def test_localhost_blocked():
    with pytest.raises(ToolExecutionError, match="blocked"):
        validate_tool_url("http://localhost/api")


def test_zero_zero_blocked():
    with pytest.raises(ToolExecutionError, match="blocked"):
        validate_tool_url("http://0.0.0.0/")


# ── DNS resolves to private IP ────────────────────────────────────────────────

def test_public_hostname_resolving_to_private_blocked():
    """A public-looking name that resolves to an RFC 1918 address is rejected."""
    with patch("socket.getaddrinfo", return_value=_addr("10.0.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://internal-api.acme.com/data")


def test_public_hostname_resolving_to_loopback_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("127.0.0.1")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://myapp.example.com/")


def test_public_hostname_resolving_to_link_local_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("169.254.169.254")):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://sneaky.example.com/")


# ── IPv6 equivalents ──────────────────────────────────────────────────────────

def test_ipv6_loopback_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("::1", socket.AF_INET6)):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://[::1]/api")


def test_ipv6_unique_local_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("fc00::1", socket.AF_INET6)):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://internal.example.com/")


def test_ipv6_link_local_blocked():
    with patch("socket.getaddrinfo", return_value=_addr("fe80::1", socket.AF_INET6)):
        with pytest.raises(ToolExecutionError, match="private"):
            validate_tool_url("http://example.com/")


# ── Allowlist enforcement ─────────────────────────────────────────────────────

def test_allowlist_exact_match_passes():
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url("http://example.com/api", allowed_domains=["example.com"])


def test_allowlist_suffix_match_passes():
    """api.example.com must match an allowlist entry of 'example.com'."""
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url("http://api.example.com/v1", allowed_domains=["example.com"])


def test_allowlist_wildcard_prefix_passes():
    """*.example.com in the allowlist matches api.example.com."""
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url("http://api.example.com/v1", allowed_domains=["*.example.com"])


def test_allowlist_blocks_non_matching_hostname():
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        with pytest.raises(ToolExecutionError, match="allowed"):
            validate_tool_url("http://evil.com/api", allowed_domains=["example.com"])


def test_allowlist_no_subdomain_escalation():
    """example.com.evil.com must NOT match an allowlist entry for example.com."""
    with patch("socket.getaddrinfo", return_value=_addr("1.2.3.4")):
        with pytest.raises(ToolExecutionError, match="allowed"):
            validate_tool_url(
                "http://example.com.evil.com/steal",
                allowed_domains=["example.com"],
            )


def test_empty_allowlist_permits_any_public_host():
    """None and [] both mean no domain restriction."""
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url("http://anything.example.com/", allowed_domains=None)
        validate_tool_url("http://anything.example.com/", allowed_domains=[])


def test_allowlist_multiple_entries_any_match_passes():
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url(
            "http://api.example.com/",
            allowed_domains=["other.com", "example.com"],
        )


# ── https scheme also allowed ─────────────────────────────────────────────────

def test_https_public_url_passes():
    with patch("socket.getaddrinfo", return_value=_PUBLIC):
        validate_tool_url("https://api.example.com/v1/data")
