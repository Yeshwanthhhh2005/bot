"""Voice endpoints (widget-facing).

MVP: POST /api/widget/tts — turn a bot answer into spoken audio. Gated on the
project having voice enabled (voice_config.enabled) so it can't be abused to
run TTS on arbitrary text. Falls under the /api/widget/ CORS prefix, so it
works from any embed origin.
"""
from __future__ import annotations

import json
import logging
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/widget", tags=["voice"])


class TTSIn(BaseModel):
    project_id: UUID
    text: str = Field(..., min_length=1, max_length=4000)
    voice: str | None = Field(default=None, max_length=32)


def _coerce_config(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except Exception:
            return {}
    return {}


@router.post("/tts")
async def widget_tts(body: TTSIn) -> Response:
    """Return MP3 audio for the given text using the project's configured voice."""
    from server.voice.tts import synthesize_openai, TTSError, DEFAULT_VOICE, DEFAULT_MODEL

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT voice_config FROM projects WHERE id = $1", body.project_id
        )
    if not row:
        raise HTTPException(404, detail="Unknown project")

    vc = _coerce_config(row["voice_config"])
    if not vc.get("enabled", False):
        # Opt-in only — keeps the paid TTS endpoint from being a free-for-all.
        raise HTTPException(403, detail="Voice is not enabled for this project")

    voice = (body.voice or vc.get("voice") or DEFAULT_VOICE)
    model = vc.get("model") or DEFAULT_MODEL

    try:
        audio = await synthesize_openai(body.text, voice=voice, model=model)
    except TTSError as e:
        logger.warning("widget_tts: synthesis failed for project=%s: %s", body.project_id, e)
        raise HTTPException(502, detail=f"Speech synthesis failed: {e}")

    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "cross-origin"},
    )


@router.post("/stt")
async def widget_stt(
    project_id: UUID = Form(...),
    audio: UploadFile = File(...),
) -> dict:
    """Transcribe a short audio clip to text (voice-call fallback / phone STT).

    Gated on the project having voice enabled, same as /tts. The browser
    prefers its own speech recognition; this covers browsers without it.
    """
    from server.voice.stt import transcribe_openai, STTError, MAX_STT_BYTES

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT voice_config FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Unknown project")

    vc = _coerce_config(row["voice_config"])
    if not vc.get("enabled", False):
        raise HTTPException(403, detail="Voice is not enabled for this project")

    data = await audio.read()
    if not data:
        raise HTTPException(400, detail="Empty audio")
    if len(data) > MAX_STT_BYTES:
        raise HTTPException(413, detail="Audio too large")

    try:
        text = await transcribe_openai(
            data,
            filename=audio.filename or "speech.webm",
            language=vc.get("language"),
        )
    except STTError as e:
        logger.warning("widget_stt: transcription failed for project=%s: %s", project_id, e)
        raise HTTPException(502, detail=f"Transcription failed: {e}")

    return {"text": text}
