"""
Simple regex-based PII detection and masking.
Used by the widget query pipeline to handle personal information
according to the project's configured pii_mode.
"""
from __future__ import annotations

import re

PII_PATTERNS: dict[str, str] = {
    "email":       r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
    "phone":       r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b",
    "ssn":         r"\b\d{3}-\d{2}-\d{4}\b",
    "credit_card": r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
    "ip_address":  r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
}


def detect_pii(text: str) -> list[dict]:
    """
    Return a list of PII findings in *text*.
    Each item: {"type": str, "value": str, "start": int, "end": int}
    """
    findings: list[dict] = []
    for pii_type, pattern in PII_PATTERNS.items():
        for m in re.finditer(pattern, text):
            findings.append(
                {"type": pii_type, "value": m.group(), "start": m.start(), "end": m.end()}
            )
    return findings


def mask_pii(text: str) -> str:
    """Replace all detected PII with [TYPE_REDACTED] placeholders."""
    for pii_type, pattern in PII_PATTERNS.items():
        text = re.sub(pattern, f"[{pii_type.upper()}_REDACTED]", text)
    return text
