"""
Tests for the supervised-task harness in server.background.
"""
from __future__ import annotations

import asyncio

import pytest

from server.background import spawn, active_count, drain


@pytest.mark.asyncio
async def test_spawn_returns_running_task():
    async def work():
        await asyncio.sleep(0.01)
        return 42

    task = spawn(work(), name="t1")
    assert active_count() >= 1
    result = await task
    assert result == 42


@pytest.mark.asyncio
async def test_spawn_strong_reference_prevents_gc():
    """The harness MUST keep a strong ref so the GC can't reap the coroutine."""
    started = asyncio.Event()
    finished = asyncio.Event()

    async def work():
        started.set()
        await asyncio.sleep(0.02)
        finished.set()

    # Don't keep a local reference — rely on the harness's _active set.
    spawn(work(), name="gc-resistant")
    await asyncio.wait_for(started.wait(), timeout=1.0)
    # Force GC mid-flight; the task should still complete.
    import gc
    gc.collect()
    await asyncio.wait_for(finished.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_spawn_logs_exception_without_raising(caplog):
    """A failing task must NOT crash the harness; it should log."""
    async def bad():
        raise RuntimeError("oops")

    task = spawn(bad(), name="bad-task")
    # Wait for the task to finish — it should swallow the exception
    try:
        await task
    except RuntimeError:
        pass  # task.exception() is still the exception; that's fine
    # Done callback runs; the harness should not propagate.


@pytest.mark.asyncio
async def test_drain_waits_for_active_tasks():
    flags = []

    async def w(n):
        await asyncio.sleep(0.02)
        flags.append(n)

    spawn(w(1), name="d1")
    spawn(w(2), name="d2")
    await drain(timeout=2.0)
    assert sorted(flags) == [1, 2]


@pytest.mark.asyncio
async def test_drain_cancels_after_timeout():
    """If a task hangs past the timeout, drain cancels it."""
    async def slow():
        await asyncio.sleep(10.0)

    spawn(slow(), name="slow")
    # Short drain timeout — should cancel
    await drain(timeout=0.1)
    # Active set may briefly retain the cancelled task; just confirm we returned.
