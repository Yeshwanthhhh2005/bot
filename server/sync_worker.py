"""
Auto-sync worker — periodically re-scrapes URL documents whose next_sync_at is due.
Started in main.py lifespan; runs as a single asyncio background loop.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os

logger = logging.getLogger(__name__)

# Intervals raised so an idle database can auto-suspend (Neon free tier sleeps
# after ~5 min idle). The old 300s/60s polls kept the DB awake 24/7 and
# exhausted the monthly compute allowance. Override via env for faster reaction.
_POLL_INTERVAL = int(os.getenv("AUTOSYNC_POLL_SECONDS", "1800"))            # 30 min
_RECOVERY_POLL_INTERVAL = int(os.getenv("RECOVERY_POLL_SECONDS", "1800"))   # 30 min
_ADVISORY_LOCK_ID = 748329156  # arbitrary unique int for BotPlexus sync worker
_RECOVERY_LOCK_ID = 748329157  # distinct lock for the recovery worker


async def _sync_document(pool, doc_id, source_url: str, sync_interval_hours: int) -> None:
    """Re-scrape one document; only re-embed if content changed."""
    from server.routes.documents import _scrape_and_process

    logger.info("auto_sync: syncing doc_id=%s url=%s", doc_id, source_url)

    # Mark as syncing
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE documents SET sync_status = 'syncing', updated_at = NOW() WHERE id = $1",
            doc_id,
        )

    try:
        from server.scraping import scrape_single_url
        text = await scrape_single_url(source_url)
    except Exception as e:
        logger.warning("auto_sync: scrape failed doc_id=%s: %s", doc_id, e)
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE documents SET
                       sync_status = 'failed',
                       next_sync_at = NOW() + ($1::text || ' hours')::interval,
                       updated_at = NOW()
                   WHERE id = $2""",
                str(sync_interval_hours), doc_id,
            )
        return

    new_hash = hashlib.sha256(text.encode()).hexdigest()

    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT content_hash FROM documents WHERE id = $1", doc_id)
    old_hash = row["content_hash"] if row else None

    if new_hash == old_hash:
        # Content unchanged — skip re-embedding, just update timestamps
        logger.info("auto_sync: no change doc_id=%s", doc_id)
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE documents SET
                       sync_status = 'synced',
                       last_synced_at = NOW(),
                       next_sync_at = NOW() + ($1::text || ' hours')::interval,
                       updated_at = NOW()
                   WHERE id = $2""",
                str(sync_interval_hours), doc_id,
            )
        return

    # Content changed — update hash and re-process
    logger.info("auto_sync: content changed, re-embedding doc_id=%s", doc_id)
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE documents SET
                   content_hash = $1,
                   sync_status = 'synced',
                   last_synced_at = NOW(),
                   next_sync_at = NOW() + ($2::text || ' hours')::interval,
                   status = 'processing',
                   updated_at = NOW()
               WHERE id = $3""",
            new_hash, str(sync_interval_hours), doc_id,
        )
    await _scrape_and_process(doc_id, text)


async def run_sync_once(pool) -> int:
    """Sync every document that is due, once. Returns how many were due.

    Holds a PostgreSQL advisory lock so only one worker syncs at a time; returns
    0 without doing anything when another worker holds it. Used by the loop
    below and by the scheduled cron endpoint (server/routes/cron.py).
    """
    async with pool.acquire() as conn:
        locked = await conn.fetchval(
            "SELECT pg_try_advisory_lock($1)", _ADVISORY_LOCK_ID
        )
        if not locked:
            logger.debug("auto_sync: another worker holds the lock, skipping")
            return 0
        try:
            rows = await conn.fetch(
                """SELECT id, source_url, sync_interval_hours
                   FROM documents
                   WHERE sync_status IN ('scheduled', 'synced')
                     AND next_sync_at IS NOT NULL
                     AND next_sync_at <= NOW()
                   LIMIT 20""",
            )
            if rows:
                logger.info("auto_sync: %d document(s) due for sync", len(rows))
                tasks = [
                    _sync_document(pool, r["id"], r["source_url"], r["sync_interval_hours"])
                    for r in rows
                ]
                await asyncio.gather(*tasks, return_exceptions=True)
            return len(rows)
        finally:
            await conn.execute(
                "SELECT pg_advisory_unlock($1)", _ADVISORY_LOCK_ID
            )


async def _sync_loop(pool) -> None:
    """Main loop: find due documents and sync them every _POLL_INTERVAL."""
    while True:
        await asyncio.sleep(_POLL_INTERVAL)
        try:
            await run_sync_once(pool)
        except Exception as e:
            logger.exception("auto_sync loop error: %s", e)


async def start_sync_loop(pool) -> None:
    """Create the background sync loop task. Call once from main.py lifespan."""
    asyncio.create_task(_sync_loop(pool), name="auto_sync_loop")
    logger.info("auto_sync: worker started (poll every %ds)", _POLL_INTERVAL)


# ── Stuck-document recovery worker ────────────────────────────────────────────

async def _run_recovery(pool, *, inline: bool = False) -> None:
    """
    Find documents stuck in 'processing' or 'embedding' longer than the configured
    timeout and either re-queue them (reprocess_count < 3) or permanently fail them.

    Uses the same resume logic as the /reprocess endpoint:
      - If some chunks were already embedded, call _embed_document_task to continue.
      - Otherwise call _process_document_task to restart parse → chunk → embed.

    With ``inline=True`` the retries are awaited before returning instead of
    being spawned as background tasks (for serverless hosts, where nothing is
    guaranteed to run after the request ends).
    """
    from server.config import get_settings
    from server.routes.documents import _embed_document_task, _process_document_task

    timeout_min: int = getattr(get_settings(), "stuck_document_timeout_minutes", 10) or 10

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, filename, reprocess_count, embedded_chunks
               FROM documents
               WHERE status IN ('processing', 'embedding')
                 AND updated_at < NOW() - ($1 * INTERVAL '1 minute')
               LIMIT 50""",
            timeout_min,
        )

    if not rows:
        return

    logger.info("recovery: found %d stuck document(s) (timeout=%dm)", len(rows), timeout_min)

    inline_jobs: list = []
    for row in rows:
        doc_id = row["id"]
        filename = row["filename"]
        reprocess_count = row["reprocess_count"] or 0
        already_embedded = row["embedded_chunks"] or 0

        if reprocess_count >= 3:
            logger.warning(
                "recovery: permanently failing doc_id=%s filename=%r"
                " (reprocess_count=%d, no retries left)",
                doc_id, filename, reprocess_count,
            )
            async with pool.acquire() as conn:
                await conn.execute(
                    """UPDATE documents
                       SET status        = 'failed',
                           error_message = 'Processing failed after 3 attempts',
                           updated_at    = NOW()
                       WHERE id = $1
                         AND status IN ('processing', 'embedding')""",
                    doc_id,
                )
        else:
            new_count = reprocess_count + 1
            logger.info(
                "recovery: retrying doc_id=%s filename=%r"
                " (attempt %d/3, already_embedded=%d)",
                doc_id, filename, new_count, already_embedded,
            )
            async with pool.acquire() as conn:
                result = await conn.execute(
                    """UPDATE documents
                       SET status          = 'uploaded',
                           reprocess_count = $1,
                           error_message   = NULL,
                           updated_at      = NOW()
                       WHERE id = $2
                         AND status IN ('processing', 'embedding')""",
                    new_count, doc_id,
                )

            # If another worker already moved the document out of the stuck state
            # between our SELECT and this UPDATE, skip it to avoid double-processing.
            if int(result.split()[-1]) == 0:
                logger.debug("recovery: doc_id=%s already transitioned, skipping", doc_id)
                continue

            # Resume embedding from where it left off when some chunks were already
            # embedded; otherwise restart the full parse → chunk → embed pipeline.
            if already_embedded > 0:
                logger.info(
                    "recovery: resuming embedding at chunk %d for doc_id=%s",
                    already_embedded, doc_id,
                )
                job = _embed_document_task(doc_id)
                job_name = f"recovery_embed_{doc_id}"
            else:
                job = _process_document_task(doc_id)
                job_name = f"recovery_process_{doc_id}"
            if inline:
                inline_jobs.append(job)
            else:
                asyncio.create_task(job, name=job_name)

    if inline_jobs:
        await asyncio.gather(*inline_jobs, return_exceptions=True)


async def run_recovery_once(pool, *, inline: bool = False) -> bool:
    """Run one recovery pass under the recovery advisory lock.

    Returns False without doing anything when another worker holds the lock.
    Advisory locks belong to the database session that took them, so the same
    connection is held from lock to unlock (unlocking on a different pooled
    connection would fail and leave the lock stuck).
    """
    async with pool.acquire() as lock_conn:
        locked = await lock_conn.fetchval(
            "SELECT pg_try_advisory_lock($1)", _RECOVERY_LOCK_ID
        )
        if not locked:
            logger.debug("recovery: another worker holds the lock, skipping this cycle")
            return False
        try:
            await _run_recovery(pool, inline=inline)
        finally:
            await lock_conn.execute(
                "SELECT pg_advisory_unlock($1)", _RECOVERY_LOCK_ID
            )
    return True


async def _recovery_loop(pool) -> None:
    """
    Background loop: periodically recover documents stuck in processing/embedding.
    Holds a PostgreSQL advisory lock so only one worker runs recovery at a time
    when multiple uvicorn processes are in play.
    """
    while True:
        await asyncio.sleep(_RECOVERY_POLL_INTERVAL)
        try:
            await run_recovery_once(pool)
        except Exception:
            logger.exception("recovery: unhandled error in recovery loop")


async def recover_stuck_on_startup(pool) -> None:
    """
    Re-queue ALL documents in non-terminal states immediately on server startup,
    regardless of age. Background tasks are in-memory only, so a server restart
    kills any in-flight pipeline and orphans the document. 'uploaded' is the
    intermediate state used by the recovery worker before it re-creates the task.
    """
    from server.routes.documents import _embed_document_task, _process_document_task

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, filename, embedded_chunks, reprocess_count
               FROM documents
               WHERE status IN ('uploaded', 'processing', 'embedding')
               ORDER BY updated_at ASC
               LIMIT 100"""
        )

    logger.info("recovery: startup scan found %d orphaned document(s)", len(rows))
    if not rows:
        return

    for row in rows:
        doc_id = row["id"]
        already_embedded = row["embedded_chunks"] or 0
        if already_embedded > 0:
            asyncio.create_task(
                _embed_document_task(doc_id),
                name=f"startup_embed_{doc_id}",
            )
        else:
            asyncio.create_task(
                _process_document_task(doc_id),
                name=f"startup_process_{doc_id}",
            )


async def start_recovery_loop(pool) -> None:
    """Create the background recovery task. Call once from main.py lifespan."""
    from server.config import get_settings
    timeout_min = getattr(get_settings(), "stuck_document_timeout_minutes", 10) or 10
    asyncio.create_task(_recovery_loop(pool), name="recovery_loop")
    logger.info(
        "recovery: worker started (poll every %ds, stuck_timeout=%dm)",
        _RECOVERY_POLL_INTERVAL,
        timeout_min,
    )
