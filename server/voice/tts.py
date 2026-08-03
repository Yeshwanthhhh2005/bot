"""Text-to-speech synthesis.

MVP: OpenAI TTS (works with the OPENAI_API_KEY already configured). A second
provider (ElevenLabs, for the premium voice tier) plugs in behind ``synthesize``
without changing callers.
"""
from __future__ import annotations

import logging

from server.config import get_settings

logger = logging.getLogger(__name__)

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

    text = (text or "").strip()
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
