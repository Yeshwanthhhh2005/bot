"""Text-to-speech synthesis.

MVP: OpenAI TTS (works with the OPENAI_API_KEY already configured). A second
provider (ElevenLabs, for the premium voice tier) plugs in behind ``synthesize``
without changing callers.
"""
from __future__ import annotations

import logging
import re

from server.config import get_settings

logger = logging.getLogger(__name__)

# ── Speech shaping ──────────────────────────────────────────────────────────
# A chat answer is written to be *read*: markdown symbols, code blocks and URLs
# are fine on screen but awful out loud ("asterisk asterisk", "h-t-t-p-s colon
# slash slash…"). The ElevenLabs support-agent prototype baked this into its
# system prompt ("Do not read out URLs, code, or long lists"); on the read-aloud
# tier we can't reshape generation (the same text is shown in chat), so we clean
# the text deterministically just before synthesis instead.
_CODE_FENCE_RE = re.compile(r"```.*?```", re.S)
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")   # [label](url) -> label
_BARE_URL_RE = re.compile(r"(?:https?://|www\.)\S+")
_MD_SYMBOL_RE = re.compile(r"[*_#>`~|]+")
_BULLET_RE = re.compile(r"(?m)^\s{0,3}[-*+]\s+")
_NEWLINES_RE = re.compile(r"\s*\n\s*")
_DUP_PUNCT_RE = re.compile(r"([.!?])[.\s]*(?=[.!?])")
# A line ending in ":" / "," / ";" then a synthesized ". " reads awkwardly.
_TRAILING_PUNCT_DOT_RE = re.compile(r"([:;,])\.\s")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")


def prepare_for_speech(text: str) -> str:
    """Strip screen-only formatting so an answer reads naturally aloud."""
    if not text:
        return text
    t = _CODE_FENCE_RE.sub(" ", text)      # drop fenced code entirely
    t = _INLINE_CODE_RE.sub(r"\1", t)      # keep inline-code content
    t = _MD_LINK_RE.sub(r"\1", t)          # [label](url) -> label
    t = _BARE_URL_RE.sub("", t)            # never read a raw URL aloud
    t = _BULLET_RE.sub("", t)              # list bullets -> plain lines
    t = _NEWLINES_RE.sub(". ", t)          # line breaks -> sentence pauses
    t = _MD_SYMBOL_RE.sub("", t)           # leftover markdown punctuation
    t = _DUP_PUNCT_RE.sub(r"\1 ", t)       # collapse ".. " / ". ." runs
    t = _TRAILING_PUNCT_DOT_RE.sub(r"\1 ", t)  # "Steps:. " -> "Steps: "
    t = _MULTISPACE_RE.sub(" ", t)
    return t.strip()

# OpenAI TTS input hard cap is 4096 chars; keep a margin.
MAX_TTS_CHARS = 4000

# Voices available on OpenAI's TTS models (tts-1 / tts-1-hd / gpt-4o-mini-tts).
OPENAI_VOICES = frozenset({
    "alloy", "ash", "ballad", "coral", "echo", "fable",
    "nova", "onyx", "sage", "shimmer", "verse",
})
DEFAULT_VOICE = "alloy"
# tts-1 is the widely-available, low-latency default. gpt-4o-mini-tts is newer
# and cheaper but not on every account, so keep the stable model as default.
DEFAULT_MODEL = "tts-1"


class TTSError(RuntimeError):
    """Raised when speech synthesis fails or is misconfigured."""


async def synthesize_openai(
    text: str,
    *,
    voice: str = DEFAULT_VOICE,
    model: str = DEFAULT_MODEL,
) -> bytes:
    """Synthesize ``text`` to MP3 audio bytes via OpenAI TTS.

    Raises TTSError on missing config / empty input / API failure.
    """
    s = get_settings()
    api_key = (s.openai_api_key or "").strip()
    if not api_key:
        raise TTSError("OpenAI API key not configured")

    text = prepare_for_speech((text or "").strip())
    if not text:
        raise TTSError("Nothing to speak")
    if len(text) > MAX_TTS_CHARS:
        text = text[:MAX_TTS_CHARS]
    if voice not in OPENAI_VOICES:
        voice = DEFAULT_VOICE

    try:
        from openai import AsyncOpenAI
    except ImportError as e:  # pragma: no cover
        raise TTSError("openai SDK not installed") from e

    client = AsyncOpenAI(api_key=api_key, timeout=float(getattr(s, "openai_timeout", 30) or 30))
    try:
        resp = await client.audio.speech.create(
            model=model, voice=voice, input=text, response_format="mp3",
        )
        # openai>=1.0 returns HttpxBinaryResponseContent; .content is the bytes.
        data = getattr(resp, "content", None)
        if not isinstance(data, (bytes, bytearray)):
            # Fall back to the streaming read API across SDK variants.
            reader = getattr(resp, "aread", None) or getattr(resp, "read", None)
            data = await reader() if reader else b""
        if not data:
            raise TTSError("empty audio from TTS")
        return bytes(data)
    except TTSError:
        raise
    except Exception as e:  # noqa: BLE001
        logger.warning("synthesize_openai failed (voice=%s model=%s): %s", voice, model, e)
        raise TTSError(str(e)) from e
