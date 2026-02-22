"""
Phase 3: Generate embeddings for text chunks via OpenAI (or mock for testing).
Uses text-embedding-3-small (1536 dimensions); batches and retries with backoff.
"""
from __future__ import annotations

import logging
import time
from typing import List

from server.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 1536  # text-embedding-3-small default


def _get_embeddings_openai(texts: List[str]) -> List[List[float]]:
    """Call OpenAI embeddings API; returns list of vectors."""
    from openai import OpenAI

    settings = get_settings()
    client = OpenAI(api_key=settings.openai_api_key or None)
    response = client.embeddings.create(
        model=settings.embedding_model,
        input=texts,
    )
    return [item.embedding for item in response.data]


def _get_embeddings_mock(texts: List[str], dim: int = EMBEDDING_DIM) -> List[List[float]]:
    """Return zero vectors (or random for testing) when no API key. Same dimension as real model."""
    return [[0.0] * dim for _ in texts]


def get_embeddings_batch(texts: List[str]) -> List[List[float]]:
    """
    Embed a batch of texts. Uses OpenAI if OPENAI_API_KEY is set; otherwise mock zero vectors.
    Raises on OpenAI API error after retries.
    """
    if not texts:
        return []
    settings = get_settings()
    dim = getattr(settings, "embedding_dimensions", EMBEDDING_DIM) or EMBEDDING_DIM
    if not (settings.openai_api_key or getattr(settings, "openai_api_key", "")):
        logger.warning("No OPENAI_API_KEY set; using zero vectors for embeddings")
        return _get_embeddings_mock(texts, dim)
    retries = getattr(settings, "embedding_retries", 3) or 3
    last_error = None
    for attempt in range(retries):
        try:
            return _get_embeddings_openai(texts)
        except Exception as e:
            last_error = e
            if attempt < retries - 1:
                delay = 2 ** attempt
                logger.warning("Embedding API attempt %s failed: %s; retry in %ss", attempt + 1, e, delay)
                time.sleep(delay)
    logger.exception("Embedding API failed after %s retries", retries)
    raise last_error
