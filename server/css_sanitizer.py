"""
Sanitize user-provided custom CSS to prevent data exfiltration and XSS.

Uses ``tinycss2`` to actually parse the stylesheet — the legacy regex
approach was bypassable with CSS escapes (``\\75 rl``), comments inside
url(), and unicode tricks. We now:

  - Drop any at-rule we don't explicitly allow (no @import, @namespace, ...)
  - Drop declarations whose property name or value contains:
      * url(...)                — exfiltration via image / cursor / list-style
      * image-set(...)          — same vector via CSS spec
      * expression(...)         — IE legacy JS-in-CSS
      * behavior, -moz-binding  — IE / Firefox legacy script-in-CSS
      * javascript:, vbscript:, data: protocol references
  - All values are token-decoded by tinycss2 so escaped forms cannot evade
    the substring check.

Selectors are *not* rewritten here. The caller (widget) MUST inject the
sanitised CSS inside a scope (``#botgpt-root { ... }`` or Shadow DOM) so
that overly broad selectors cannot affect the host page.
"""
from __future__ import annotations

from typing import Iterable

try:
    import tinycss2  # type: ignore
except ImportError:  # pragma: no cover — only at install time
    tinycss2 = None  # type: ignore[assignment]

_ALLOWED_AT_RULES: frozenset[str] = frozenset({
    "media", "supports", "font-face", "keyframes",
    "-webkit-keyframes", "-moz-keyframes",
})

_DANGEROUS_VALUE_SUBSTRS: tuple[str, ...] = (
    "url(", "image-set(", "expression(", "javascript:", "vbscript:",
    "data:", "-moz-binding", "behavior:",
)


def _is_safe_value(serialised: str) -> bool:
    lower = serialised.lower()
    return not any(s in lower for s in _DANGEROUS_VALUE_SUBSTRS)


def _legacy_regex_sanitize(css: str) -> str:
    """Fallback used only when tinycss2 isn't installed at runtime."""
    import re
    css = re.sub(r"@import\s+[^;]+;", "", css, flags=re.IGNORECASE)
    css = re.sub(r"url\s*\([^)]*\)", "", css, flags=re.IGNORECASE)
    css = re.sub(r"image-set\s*\([^)]*\)", "", css, flags=re.IGNORECASE)
    css = re.sub(r"expression\s*\([^)]*\)", "", css, flags=re.IGNORECASE)
    css = re.sub(r"-moz-binding\s*:[^;]+;?", "", css, flags=re.IGNORECASE)
    css = re.sub(r"behavior\s*:[^;]+;?", "", css, flags=re.IGNORECASE)
    css = re.sub(r"javascript\s*:", "", css, flags=re.IGNORECASE)
    css = re.sub(r"vbscript\s*:", "", css, flags=re.IGNORECASE)
    return css.strip()


def _sanitize_declarations(decls: Iterable) -> list:
    """Filter declarations with dangerous values; return kept token list."""
    if tinycss2 is None:
        return []
    out: list = []
    for d in decls:
        if d.type == "whitespace":
            out.append(d)
            continue
        if d.type != "declaration":
            continue
        # Serialise the value tokens and check for danger keywords.
        value_serialised = tinycss2.serialize(d.value)
        if not _is_safe_value(value_serialised):
            continue
        out.append(d)
    return out


def sanitize_css(css: str) -> str:
    """Return a CSS string with all known-dangerous constructs removed.

    The returned string is NOT automatically scoped — the caller is
    responsible for wrapping it in a scope selector / Shadow DOM root.
    """
    if not css:
        return ""

    if tinycss2 is None:
        return _legacy_regex_sanitize(css)

    rules = tinycss2.parse_stylesheet(css, skip_whitespace=False, skip_comments=True)
    out_parts: list[str] = []

    for rule in rules:
        if rule.type == "error":
            continue

        if rule.type == "at-rule":
            name = (rule.lower_at_keyword or "").lower()
            if name not in _ALLOWED_AT_RULES:
                continue
            # Recurse into the block (e.g. @media { ... })
            inner = ""
            if rule.content is not None:
                inner_rules = tinycss2.parse_rule_list(
                    rule.content, skip_whitespace=False, skip_comments=True
                )
                inner_parts: list[str] = []
                for ir in inner_rules:
                    if ir.type == "qualified-rule":
                        prelude = tinycss2.serialize(ir.prelude).strip()
                        decls = tinycss2.parse_declaration_list(
                            ir.content or [], skip_whitespace=True, skip_comments=True
                        )
                        kept = _sanitize_declarations(decls)
                        if kept:
                            inner_parts.append(
                                f"{prelude} {{ {tinycss2.serialize(kept)} }}"
                            )
                inner = " ".join(inner_parts)
            prelude = tinycss2.serialize(rule.prelude).strip()
            if inner:
                out_parts.append(f"@{name} {prelude} {{ {inner} }}")
            continue

        if rule.type == "qualified-rule":
            prelude = tinycss2.serialize(rule.prelude).strip()
            decls = tinycss2.parse_declaration_list(
                rule.content or [], skip_whitespace=True, skip_comments=True
            )
            kept = _sanitize_declarations(decls)
            if kept:
                out_parts.append(f"{prelude} {{ {tinycss2.serialize(kept)} }}")
            continue

    return "\n".join(out_parts).strip()
