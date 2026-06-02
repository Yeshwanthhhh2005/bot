"""
URL and sitemap scraping utilities (Feature 5).

All outbound HTTP is routed through ``server.tools.safe_http`` so the SSRF
guard is applied uniformly (RFC1918 / metadata / loopback blocks, redirect
revalidation, body-size cap).
"""
from __future__ import annotations

import asyncio
import logging
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

# defusedxml is used to parse sitemap XML — protects against billion-laughs
# and external-entity attacks that ET.fromstring is vulnerable to.
try:
    from defusedxml.ElementTree import fromstring as _safe_fromstring
except ImportError:  # pragma: no cover — fall back at install-time only
    _safe_fromstring = ET.fromstring  # type: ignore[assignment]

from server.tools.safe_http import SafeHTTPError, safe_client

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": "BotPlexus-Scraper/1.0 (+https://botgpt.app)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}
_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=10.0, pool=5.0)
_MAX_SITEMAP_PAGES = 50
# Per-page body cap: 5 MB. Anything larger is truncated server-side rather
# than ingested. Protects against multi-GB pages OOMing the worker.
_MAX_BODY_BYTES = 5 * 1024 * 1024


class ScrapeError(Exception):
    """Raised when scraping fails (SSRF block, HTTP error, parse error)."""


def _extract_text(html: str) -> str:
    """Strip nav/footer/script/style tags and return clean body text."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    import re
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


async def scrape_single_url(url: str) -> str:
    """
    Fetch a single URL and return its readable text content.

    Outbound requests are SSRF-guarded; the response body is capped at
    ``_MAX_BODY_BYTES`` to keep memory bounded. Raises ``ScrapeError`` on
    SSRF rejection or HTTP error.
    """
    async with safe_client(
        timeout=_TIMEOUT,
        follow_redirects=True,
        headers=_HEADERS,
    ) as client:
        try:
            resp = await client.get(url, max_body_bytes=_MAX_BODY_BYTES)
            resp.raise_for_status()
        except SafeHTTPError as exc:
            raise ScrapeError(f"URL blocked: {exc}") from exc

    content_type = resp.headers.get("content-type", "")
    if "html" not in content_type and "xml" not in content_type:
        return resp.text.strip()
    return _extract_text(resp.text)


def _parse_sitemap_urls(xml_text: str, base_url: str) -> list[str]:
    """Extract <loc> URLs from a sitemap XML string (defused parser)."""
    urls: list[str] = []
    try:
        root = _safe_fromstring(xml_text)
    except ET.ParseError:
        return urls
    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if tag == "loc" and elem.text:
            loc = elem.text.strip()
            if loc.startswith("http"):
                urls.append(loc)
            else:
                urls.append(urljoin(base_url, loc))
    return urls


async def scrape_sitemap(sitemap_url: str) -> list[tuple[str, str]]:
    """
    Fetch a sitemap XML, extract up to ``_MAX_SITEMAP_PAGES`` URLs, scrape each.
    Returns list of (url, text_content) tuples.
    """
    async with safe_client(
        timeout=_TIMEOUT,
        follow_redirects=True,
        headers=_HEADERS,
    ) as client:
        try:
            resp = await client.get(sitemap_url, max_body_bytes=_MAX_BODY_BYTES)
            resp.raise_for_status()
        except SafeHTTPError as exc:
            raise ScrapeError(f"Sitemap URL blocked: {exc}") from exc
        sitemap_xml = resp.text

    urls = _parse_sitemap_urls(sitemap_xml, sitemap_url)
    if not urls:
        text = _extract_text(sitemap_xml)
        return [(sitemap_url, text)] if text else []

    urls = urls[:_MAX_SITEMAP_PAGES]
    results: list[tuple[str, str]] = []

    async with safe_client(
        timeout=_TIMEOUT,
        follow_redirects=True,
        headers=_HEADERS,
    ) as client:
        for i, url in enumerate(urls):
            if i > 0:
                await asyncio.sleep(1.0)
            try:
                resp = await client.get(url, max_body_bytes=_MAX_BODY_BYTES)
                resp.raise_for_status()
                text = _extract_text(resp.text)
                if text:
                    results.append((url, text))
            except SafeHTTPError as e:
                logger.warning("scrape_sitemap: SSRF block for %s: %s", url, e)
            except Exception as e:
                logger.warning("scrape_sitemap: failed to fetch %s: %s", url, e)

    return results
