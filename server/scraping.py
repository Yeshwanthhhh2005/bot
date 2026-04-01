"""
URL and sitemap scraping utilities (Feature 5).
Uses httpx for async HTTP and BeautifulSoup for HTML content extraction.
"""
from __future__ import annotations

import asyncio
import logging
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": "BotGPT-Scraper/1.0 (+https://botgpt.app)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}
_TIMEOUT = 20.0
_MAX_SITEMAP_PAGES = 50


def _extract_text(html: str) -> str:
    """Strip nav/footer/script/style tags and return clean body text."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    # Collapse blank lines
    import re
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


async def scrape_single_url(url: str) -> str:
    """
    Fetch a single URL and return its readable text content.
    Raises httpx.HTTPError on network / status errors.
    """
    async with httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
    content_type = resp.headers.get("content-type", "")
    if "html" not in content_type and "xml" not in content_type:
        # Plain text or binary — return raw text
        return resp.text.strip()
    return _extract_text(resp.text)


def _parse_sitemap_urls(xml_text: str, base_url: str) -> list[str]:
    """Extract <loc> URLs from a sitemap XML string."""
    urls: list[str] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return urls
    ns_map = {
        "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "": "",
    }
    # Handle both sitemap index and urlset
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
    Fetch a sitemap XML, extract up to _MAX_SITEMAP_PAGES URLs, scrape each.
    Returns list of (url, text_content) tuples.
    Delays 1 second between page fetches to be polite.
    """
    async with httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True) as client:
        resp = await client.get(sitemap_url)
        resp.raise_for_status()
        sitemap_xml = resp.text

    urls = _parse_sitemap_urls(sitemap_xml, sitemap_url)
    if not urls:
        # Maybe the URL itself is a page, not a sitemap
        text = _extract_text(sitemap_xml)
        return [(sitemap_url, text)] if text else []

    urls = urls[:_MAX_SITEMAP_PAGES]
    results: list[tuple[str, str]] = []

    async with httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True) as client:
        for i, url in enumerate(urls):
            if i > 0:
                await asyncio.sleep(1.0)
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                text = _extract_text(resp.text)
                if text:
                    results.append((url, text))
            except Exception as e:
                logger.warning("scrape_sitemap: failed to fetch %s: %s", url, e)

    return results
