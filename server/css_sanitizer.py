"""
Sanitize user-provided custom CSS to prevent data exfiltration and XSS.
Strips dangerous constructs while preserving legitimate styling.
"""
from __future__ import annotations

import re


def sanitize_css(css: str) -> str:
    """Remove dangerous CSS constructs. Returns cleaned CSS string."""
    if not css:
        return ""

    # Remove @import rules (external stylesheet loading)
    css = re.sub(r'@import\s+[^;]+;', '/* @import removed */', css, flags=re.IGNORECASE)

    # Remove url() — prevents data exfiltration via background-image, list-style, cursor, etc.
    css = re.sub(r'url\s*\([^)]*\)', '/* url() removed */', css, flags=re.IGNORECASE)

    # Remove expression() — IE legacy JS-in-CSS
    css = re.sub(r'expression\s*\([^)]*\)', '/* expression() removed */', css, flags=re.IGNORECASE)

    # Remove -moz-binding (Firefox XBL)
    css = re.sub(r'-moz-binding\s*:[^;]+;?', '/* -moz-binding removed */', css, flags=re.IGNORECASE)

    # Remove behavior (IE .htc files)
    css = re.sub(r'behavior\s*:[^;]+;?', '/* behavior removed */', css, flags=re.IGNORECASE)

    # Remove javascript: protocol in any remaining context
    css = re.sub(r'javascript\s*:', '/* js removed */', css, flags=re.IGNORECASE)

    return css.strip()
