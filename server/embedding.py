"""
Phase 3: Generate embeddings for text chunks via OpenAI (or mock for testing).
Uses text-embedding-3-small (1536 dimensions); batches and retries with async backoff.

A1: Fully async using AsyncOpenAI + await asyncio.sleep() — no blocking time.sleep().
A3: Passes openai_timeout from config to AsyncOpenAI client.
"""
from __future__ import annotations

import asyncio
import logging
from typing import List

from server.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 1536  # text-embedding-3-small default


async def _get_embeddings_openai_async(texts: List[str]) -> List[List[float]]:
    """Call OpenAI embeddings API asynchronously; returns list of vectors."""
    from openai import AsyncOpenAI

    settings = get_settings()
    client = AsyncOpenAI(
        api_key=settings.openai_api_key or None,
        timeout=settings.openai_timeout,
    )
    response = await client.embeddings.create(
        model=settings.embedding_model,
        input=texts,
    )
    return [item.embedding for item in response.data]


def _get_embeddings_mock(texts: List[str], dim: int = EMBEDDING_DIM) -> List[List[float]]:
    """Return zero vectors when no API key. Same dimension as real model."""
    return [[0.0] * dim for _ in texts]


async def get_embeddings_batch(texts: List[str]) -> List[List[float]]:
    """
    Embed a batch of texts. Uses AsyncOpenAI if OPENAI_API_KEY is set; otherwise mock zero vectors.
    Raises on OpenAI API error after retries with async exponential backoff.
    """
    if not texts:
        return []
    settings = get_settings()
    dim = getattr(settings, "embedding_dimensions", EMBEDDING_DIM) or EMBEDDING_DIM
    if not (settings.openai_api_key or ""):
        logger.warning("No OPENAI_API_KEY set; using zero vectors for embeddings")
        return _get_embeddings_mock(texts, dim)
    retries = getattr(settings, "embedding_retries", 3) or 3
    last_error: Exception = RuntimeError("no attempts made")
    for attempt in range(retries):
        try:
            return await _get_embeddings_openai_async(texts)
        except Exception as e:
            last_error = e
            if attempt < retries - 1:
                delay = 2 ** attempt
                logger.warning(
                    "Embedding API attempt %s failed: %s; retry in %ss", attempt + 1, e, delay
                )
                await asyncio.sleep(delay)
    logger.exception("Embedding API failed after %s retries", retries)
    raise last_error
