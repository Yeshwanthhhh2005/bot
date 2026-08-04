"""Speech-to-text (transcription).

Server-side STT via OpenAI Whisper. The widget prefers the browser's built-in
speech recognition when available (lower latency, free); this endpoint is the
fallback that makes the voice call work on browsers without it (Firefox) and is
the transcription path for phone calls later. Same OPENAI_API_KEY as TTS.
"""
from __future__ import annotations

import logging

from server.config import get_settings

logger = logging.getLogger(__name__)

# Whisper hard limit is 25MB; keep a margin. A minute of Opus/webm is well under.
MAX_STT_BYTES = 20 * 1024 * 1024
DEFAULT_STT_MODEL = "whisper-1"


class STTError(RuntimeError):
    """Raised when transcription fails or is misconfigured."""


async def transcribe_openai(
    audio: bytes,
    *,
    filename: str = "speech.webm",
    language: str | None = None,
    model: str = DEFAULT_STT_MODEL,
) -> str:
    """Transcribe ``audio`` bytes to text via OpenAI Whisper.

    ``language`` is an optional ISO-639-1 hint (e.g. "en") that improves
    accuracy and latency when the caller knows the expected language.
    Raises STTError on missing config / empty input / API failure.
    """
    s = get_settings()
    api_key = (s.openai_api_key or "").strip()
    if not api_key:
        raise STTError("OpenAI API key not configured")
    if not audio:
        raise STTError("No audio")
    if len(audio) > MAX_STT_BYTES:
        raise STTError("Audio too large")

    try:
        from openai import AsyncOpenAI
    except ImportError as e:  # pragma: no cover
        raise STTError("openai SDK not installed") from e

    client = AsyncOpenAI(api_key=api_key, timeout=float(getattr(s, "openai_timeout", 30) or 30))
    kwargs: dict = {"model": model, "file": (filename, audio)}
    lang = (language or "").strip().lower()
    # Whisper wants a 2-letter code; ignore anything else so a bad hint can't
    # reject an otherwise-fine request.
    if len(lang) == 2:
        kwargs["language"] = lang

    try:
        resp = await client.audio.transcriptions.create(**kwargs)
        text = getattr(resp, "text", None)
        return (text or "").strip()
    except Exception as e:  # noqa: BLE001
        logger.warning("transcribe_openai failed (model=%s): %s", model, e)
        raise STTError(str(e)) from e
