"""
Background-task harness.

`asyncio.create_task(...)` has two failure modes that bite in production:

  1. The task object is garbage-collected mid-flight if no strong reference
     is held — Python's GC can cancel it without warning.
  2. Exceptions inside the task are silently dropped unless someone awaits
     the task or attaches a done callback.

Use ``spawn(...)`` from this module instead. It:

  - Keeps a strong reference until completion (no GC surprise).
  - Logs any exception via ``logger.exception`` (Sentry will pick it up if
    the SDK is initialised).
  - Tracks open tasks in a set for visibility / draining at shutdown.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Coroutine, TypeVar

logger = logging.getLogger(__name__)


def inline_mode() -> bool:
    """True when work must finish inside the request instead of after it.

    On serverless hosts (Vercel), the instance can be frozen or scaled away
    once the response is sent, so a task left running "in the background"
    may never finish. Set BACKGROUND_INLINE=true there. Vercel's own
    VERCEL=1 variable turns it on too, in case BACKGROUND_INLINE is not set.
    """
    flag = (os.getenv("BACKGROUND_INLINE") or "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return (os.getenv("VERCEL") or "").strip() == "1"

_T = TypeVar("_T")

# Holds a strong reference to every in-flight background task so the GC
# cannot reap them. Keys remove themselves via the done-callback below.
_active: set[asyncio.Task] = set()


def _on_done(task: asyncio.Task) -> None:
    _active.discard(task)
    if task.cancelled():
        logger.debug("background task cancelled: name=%s", task.get_name())
        return
    exc = task.exception()
    if exc is not None:
        logger.exception(
            "background task failed: name=%s",
            task.get_name(),
            exc_info=exc,
        )


def spawn(coro: Coroutine[None, None, _T], *, name: str | None = None) -> asyncio.Task[_T]:
    """
    Fire-and-forget but supervised. Returns the Task in case the caller
    wants to await it later; ignoring the return value is safe.
    """
    task = asyncio.create_task(coro, name=name or "bg-task")
    _active.add(task)
    task.add_done_callback(_on_done)
    return task


def active_count() -> int:
    return len(_active)


async def drain(timeout: float = 5.0) -> None:
    """
    Wait for all in-flight background tasks to finish, up to ``timeout``.
    Useful in lifespan shutdown.
    """
    if not _active:
        return
    pending = list(_active)
    try:
        await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout)
    except asyncio.TimeoutError:
        logger.warning(
            "background.drain: %d task(s) still running after %.1fs; cancelling",
            len(_active),
            timeout,
        )
        for t in list(_active):
            t.cancel()
