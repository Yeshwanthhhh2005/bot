"""
Documents API: upload, list, delete, and background parsing/chunking (Phase 2).
Phase 7: Async background processing — parse and embed run via FastAPI BackgroundTasks so upload returns immediately; frontend polls for status. For scale, consider Celery/Redis.
Phase 3 (infra): File I/O abstracted via get_storage() — supports local filesystem or S3-compatible storage.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.cache import query_cache
from server.permissions import check_project_permission
from server.chunking import chunk_text
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.parsing import parse_document
from server.storage import get_storage
from server.usage import (
    check_document_limit,
    check_feature_access,
    check_file_size_limit,
    check_scrape_limit,
    increment_document_usage,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"])


async def _run_or_defer(background_tasks: BackgroundTasks, fn, *args) -> None:
    """Queue ``fn(*args)`` to run after the response, or run it now.

    On serverless hosts (see server.background.inline_mode) nothing is
    guaranteed to run after the response, so the work is awaited here and the
    request returns once the document is processed. The frontend polls status
    either way, so both paths look the same to it.
    """
    from server.background import inline_mode

    if inline_mode():
        await fn(*args)
    else:
        background_tasks.add_task(fn, *args)

async def _get_user_default_project(pool, user_id: UUID) -> UUID:
    """Return the user's first project (owned or team member). Raises 400 if none found."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id FROM (
                   SELECT id, created_at FROM projects WHERE user_id = $1
                   UNION
                   SELECT p.id, p.created_at FROM projects p
                   JOIN team_members tm ON tm.project_id = p.id
                   WHERE tm.user_id = $1 AND tm.status = 'active'
               ) sub
               ORDER BY created_at ASC LIMIT 1""",
            user_id,
        )
    if not row:
        raise HTTPException(400, detail="No project found. Please complete login to initialize your workspace.")
    return row["id"]


async def _verify_project_ownership(pool, project_id: UUID, user_id: UUID) -> None:
    """Raise 404 if project_id does not belong to user_id."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

ALLOWED_EXTENSIONS = {
    ".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".txt", ".log",
    ".md", ".markdown", ".html", ".htm", ".xml", ".json", ".yaml", ".yml",
}

# Global concurrency cap on parse+embed work so an upload burst can't blow memory
# or saturate OpenAI.  Each task holds a whole file in RAM while parsing, so this
# is the most direct knob for peak resource usage.  Tunable via env via
# Settings.document_processing_concurrency.
import asyncio as _asyncio_for_sem
_PROCESS_SEMAPHORE: "_asyncio_for_sem.Semaphore | None" = None


def _get_processing_semaphore() -> "_asyncio_for_sem.Semaphore":
    """Lazy-init the semaphore so it binds to the running event loop."""
    global _PROCESS_SEMAPHORE
    if _PROCESS_SEMAPHORE is None:
        n = getattr(get_settings(), "document_processing_concurrency", 4) or 4
        _PROCESS_SEMAPHORE = _asyncio_for_sem.Semaphore(n)
    return _PROCESS_SEMAPHORE


def _upload_root() -> Path:
    root = Path(__file__).resolve().parent.parent.parent
    return root / get_settings().uploads_dir


def _db_unavailable_detail() -> str:
    """Return user-facing message when get_pool() fails (pool not ready or DATABASE_URL missing)."""
    if (get_settings().database_url or "").strip():
        return (
            "Database is still connecting or connection failed. "
            "Wait a few seconds and try again, or check DATABASE_URL and network."
        )
    return (
        "Database not available. Add DATABASE_URL to .env in the project root "
        "(Neon or Postgres connection string) and restart the server."
    )


# Max filename length on disk; extension preserved
MAX_FILENAME_LENGTH = 200


def _sanitize_filename(name: str) -> str:
    """Remove path parts and unsafe chars; preserve one extension. Production-safe."""
    base = Path(name).name
    if not base or base in (".", ".."):
        return "document.txt"
    base = re.sub(r"[^\w\s.\-]", "", base, flags=re.UNICODE).strip()
    if not base:
        return "document.txt"
    if len(base) > MAX_FILENAME_LENGTH:
        ext = Path(base).suffix
        base = base[: MAX_FILENAME_LENGTH - len(ext)] + ext
    return base


async def _set_status(pool, doc_id: UUID, status: str, error_message: str | None = None) -> None:
    async with pool.acquire() as conn:
        if error_message is not None:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now(), error_message = $2 WHERE id = $3",
                status,
                error_message[:500] if len(error_message) > 500 else error_message,
                doc_id,
            )
        else:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now(), error_message = NULL WHERE id = $2",
                status,
                doc_id,
            )


async def _process_document_task(doc_id: UUID, _attempt: int = 0) -> None:
    """Background: parse file, chunk, insert chunks, set document status done/error.
    F3: Retries up to 3 times with exponential backoff on failure.
    Top-level try/except guarantees the document never stays silently stuck.
    """
    MAX_RETRIES = 3
    logger.info("process_document start: doc_id=%s attempt=%s", doc_id, _attempt)
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("process_document: no database pool")
        return
    # Bound concurrent parse+embed work so upload bursts can't OOM the host or
    # saturate the OpenAI rate limit.  Documents waiting here stay in 'processing'
    # status — the recovery worker will not interfere because they are not stuck,
    # they are queued.
    sem = _get_processing_semaphore()
    async with sem:
        try:
            await _process_document_inner(pool, doc_id, _attempt, MAX_RETRIES)
        except Exception as e:
            logger.exception("process_document fatal doc_id=%s: %s", doc_id, e)
            try:
                await _set_status(pool, doc_id, "error", f"Processing crashed: {type(e).__name__}")
            except Exception:
                logger.exception("process_document: failed to record error status doc_id=%s", doc_id)


async def _process_document_inner(pool, doc_id: UUID, _attempt: int, MAX_RETRIES: int) -> None:
    import asyncio

    # Fetch stored filename — needed to build the storage key
    async with pool.acquire() as conn:
        doc_row = await conn.fetchrow(
            "SELECT stored_filename FROM documents WHERE id = $1", doc_id
        )
    stored_filename = doc_row["stored_filename"] if doc_row else None
    if not stored_filename:
        logger.warning("process_document: no stored_filename for doc_id=%s", doc_id)
        await _set_status(pool, doc_id, "error", "File not found")
        return

    storage = get_storage()
    key = f"{doc_id}/{stored_filename}"
    if not await storage.exists(key):
        logger.warning("process_document: file not found doc_id=%s key=%s", doc_id, key)
        await _set_status(pool, doc_id, "error", "File not found")
        return

    suffix = Path(stored_filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        await _set_status(pool, doc_id, "error", "Unsupported format")
        return

    tmp_path: Path | None = None
    try:
        logger.info("process_document parsing: doc_id=%s key=%s", doc_id, key)
        file_bytes = await storage.read(key)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = Path(tmp.name)
        text = await asyncio.to_thread(parse_document, tmp_path, suffix)
    except Exception as e:
        logger.exception("parse_document failed doc_id=%s attempt=%s: %s", doc_id, _attempt, e)
        if _attempt < MAX_RETRIES - 1:
            delay = 2 ** _attempt
            logger.info("process_document retry in %ss doc_id=%s", delay, doc_id)
            await asyncio.sleep(delay)
            await _process_document_task(doc_id, _attempt + 1)
        else:
            async with pool.acquire() as conn:
                rc_row = await conn.fetchrow("SELECT reprocess_count FROM documents WHERE id = $1", doc_id)
            reprocess_count = rc_row["reprocess_count"] if rc_row else 0
            final_status = "failed" if reprocess_count >= 3 else "error"
            # Surface the real reason (e.g. "binary file" / "no readable text")
            # so the user knows how to fix it, instead of a generic "Parse failed".
            await _set_status(pool, doc_id, final_status, str(e)[:300] or "Parse failed")
        return
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    chunks = await asyncio.to_thread(chunk_text, text)
    logger.info("process_document chunking done: doc_id=%s chunks=%s", doc_id, len(chunks))

    if not chunks:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, error_message = $2, updated_at = now() WHERE id = $3",
                "error",
                "No text could be extracted from this document. If it's a scanned PDF, OCR is required.",
                doc_id,
            )
        return

    # Bulk insert: executemany is ~50× faster than one INSERT per chunk for
    # large documents.  The transaction makes the DELETE + INSERT atomic so a
    # crash mid-insert leaves the previous successful state, not a half-written one.
    chunk_rows = [(doc_id, c, i) for i, c in enumerate(chunks)]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM chunks WHERE document_id = $1", doc_id)
            await conn.executemany(
                "INSERT INTO chunks (document_id, text, chunk_index) VALUES ($1, $2, $3)",
                chunk_rows,
            )
            await conn.execute(
                "UPDATE documents SET status = $1, embedded_chunks = 0, updated_at = now() WHERE id = $2",
                "embedding", doc_id,
            )
    logger.info("process_document done: doc_id=%s chunks=%s", doc_id, len(chunks))
    await _embed_document_task(doc_id)


async def _embed_document_task(doc_id: UUID) -> None:
    """Phase 3: embed all chunks for a document, then set status done. Batches and retries."""
    import time
    t0 = time.monotonic()
    logger.info("embed_document start: doc_id=%s", doc_id)
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("embed_document: no database pool")
        return
    settings = get_settings()
    batch_size = getattr(settings, "embedding_batch_size", 50) or 50
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, text FROM chunks WHERE document_id = $1 AND embedding IS NULL ORDER BY chunk_index",
            doc_id,
        )
    if not rows:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
                "done",
                doc_id,
            )
        logger.info("embed_document: no chunks to embed doc_id=%s", doc_id)
        return
    try:
        total_batches = (len(rows) + batch_size - 1) // batch_size
        for batch_num, i in enumerate(range(0, len(rows), batch_size), start=1):
            batch = rows[i : i + batch_size]
            texts = [r["text"] for r in batch]
            logger.info("embed_document batch %s/%s: doc_id=%s chunks=%s", batch_num, total_batches, doc_id, len(batch))
            # Run blocking OpenAI API call in a thread to keep event loop free
            vectors = await get_embeddings_batch(texts)
            # Bulk UPDATE via executemany — one round trip per batch instead of
            # one per chunk.  Transaction keeps the batch atomic so a crash
            # mid-batch can be safely retried (only NULL embeddings get re-fetched).
            update_rows = [(vec, row["id"]) for row, vec in zip(batch, vectors)]
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.executemany(
                        "UPDATE chunks SET embedding = $1 WHERE id = $2",
                        update_rows,
                    )
            # Update progress using an exact count to avoid drift on partial failures
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE documents SET embedded_chunks = "
                    "(SELECT count(*) FROM chunks WHERE document_id = $1 AND embedding IS NOT NULL),"
                    " updated_at = now() WHERE id = $1",
                    doc_id,
                )
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
                "done",
                doc_id,
            )
            # Fetch project_id + filename so we can invalidate the cache and
            # tell the owner which file finished training.
            proj_row = await conn.fetchrow(
                "SELECT project_id, filename FROM documents WHERE id = $1", doc_id,
            )
        if proj_row:
            # Scope the wipe to this project's cached answers — the global "q:"
            # prefix used to nuke every project's cache on any doc embed.
            await query_cache.adelete_prefix(f"q:{proj_row['project_id']}:")
            # Also bump the semantic-cache KB version so embedding-keyed
            # cached answers are invalidated on the next lookup. Cheap
            # in-process counter bump.
            try:
                from server.semantic_cache import bump_kb_version
                bump_kb_version(proj_row["project_id"])
            except Exception:
                logger.exception("embed_document: failed to bump semantic cache KB version")
            try:
                from server.notifications import notify_project_owner
                await notify_project_owner(
                    pool,
                    proj_row["project_id"],
                    category="training",
                    severity="success",
                    title="Training complete",
                    description=(
                        f"'{proj_row['filename']}' has been processed and added "
                        f"to your knowledge base."
                    ),
                    link="/app/upload",
                    metadata={"document_id": str(doc_id)},
                )
            except Exception:
                logger.exception("notify_project_owner: training-done failed doc_id=%s", doc_id)
        elapsed = time.monotonic() - t0
        logger.info("embed_document done: doc_id=%s chunks=%s elapsed=%.2fs", doc_id, len(rows), elapsed)
    except Exception as e:
        logger.exception("embed_document failed for %s: %s", doc_id, e)
        # After 3 failed reprocess attempts mark as permanently failed
        async with pool.acquire() as conn:
            rc_row = await conn.fetchrow("SELECT reprocess_count FROM documents WHERE id = $1", doc_id)
        reprocess_count = rc_row["reprocess_count"] if rc_row else 0
        final_status = "failed" if reprocess_count >= 3 else "error"
        await _set_status(pool, doc_id, final_status, "Embedding failed")
        # Tell the owner the training failed.
        try:
            async with pool.acquire() as conn:
                proj_row = await conn.fetchrow(
                    "SELECT project_id, filename FROM documents WHERE id = $1", doc_id,
                )
            if proj_row:
                from server.notifications import notify_project_owner
                await notify_project_owner(
                    pool,
                    proj_row["project_id"],
                    category="training",
                    severity="error",
                    title="Training failed",
                    description=(
                        f"We couldn't finish training on '{proj_row['filename']}'. "
                        f"Open the Train page to retry."
                    ),
                    link="/app/upload",
                    metadata={"document_id": str(doc_id)},
                )
        except Exception:
            logger.exception("notify_project_owner: training-error failed doc_id=%s", doc_id)


class DocumentOut(BaseModel):
    id: UUID
    name: str
    status: str
    created_at: str
    size_bytes: int | None = None
    chunks_total: int = 0
    chunks_embedded: int = 0
    error_message: str | None = None
    # Auto-sync fields
    source_url: str | None = None
    sync_interval_hours: int | None = None
    last_synced_at: str | None = None
    next_sync_at: str | None = None
    sync_status: str = "none"


@router.post("/upload", response_model=list[DocumentOut])
async def upload_documents(
    background_tasks: BackgroundTasks,
    project_id: UUID | None = None,
    files: list[UploadFile] = File(...),
    current_user: TokenData = Depends(get_current_user),
) -> list[DocumentOut]:
    """
    Upload one or more documents. Files are saved, document rows created with status
    'processing', and background parsing/chunking is triggered. Returns immediately
    with document metadata.
    """
    if not files:
        raise HTTPException(400, detail="No files provided")
    settings = get_settings()
    max_files = getattr(settings, "upload_max_files_per_request", 20) or 20
    if len(files) > max_files:
        raise HTTPException(
            400,
            detail=f"Too many files: maximum {max_files} per request",
        )
    max_bytes = settings.upload_max_size_mb * 1024 * 1024
    allowed = set(settings.allowed_upload_extensions)
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "manage_documents")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    await check_document_limit(pool, current_user.user_id)

    # Chunk size for streaming read (avoid loading entire file into memory at once)
    STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB

    result: list[DocumentOut] = []
    # MIME bytes → allowed extensions. Used to refute extension-spoofing.
    # We deliberately DO NOT trust a generic "application/zip" as docx/xlsx
    # — libmagic can't tell an Office Open XML package from an arbitrary
    # zip just by sniffing. Real docx/xlsx files have their own MIME types
    # *if* libmagic was built with the office-mime database; otherwise the
    # zip-internals check below (looks for `[Content_Types].xml`) is the
    # authoritative test.
    # Map each sniffed MIME to the extensions it may legitimately carry. The
    # check below only rejects when the sniff maps to a set the file's
    # extension is NOT in (extension-spoof), so binary formats stay strict
    # (a real PDF must sniff as application/pdf, etc.).
    #
    # All the text-based formats (.txt/.csv/.md/.html/.htm/.json) are very
    # commonly sniffed by libmagic as "text/plain" regardless of their real
    # extension, so every text extension is accepted under text/plain (and the
    # more specific text sniffs). These are all parsed strictly as text by
    # server/parsing.py, so there is no spoof/exec risk in being lenient here.
    # Previously text/plain only allowed {.txt,.csv}, which silently rejected
    # perfectly valid .md / .json / .html uploads the UI advertises as supported.
    _TEXT_EXTS = {".txt", ".csv", ".tsv", ".log", ".md", ".markdown",
                  ".html", ".htm", ".xml", ".json", ".yaml", ".yml"}
    _ALLOWED_MIME = {
        "application/pdf": {".pdf"},
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {".docx"},
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {".xlsx"},
        "text/plain": _TEXT_EXTS,
        "text/csv": {".csv"},
        "text/tab-separated-values": {".tsv"},
        "application/csv": {".csv"},
        "text/markdown": {".md", ".markdown", ".txt"},
        "text/html": {".html", ".htm", ".xml"},
        "application/xhtml+xml": {".html", ".htm"},
        "text/xml": {".html", ".htm", ".xml"},
        "application/xml": {".html", ".htm", ".xml"},
        "application/json": {".json"},
        "text/json": {".json"},
    }
    # MIME types we explicitly accept as a generic zip but require the
    # zip-internals check to differentiate (see below). When the sniff is
    # exactly this, we let the zip inspection decide.
    _GENERIC_ZIP_MIMES = {"application/zip", "application/octet-stream"}
    try:
        import magic as _magic  # python-magic (libmagic binding)
    except Exception:
        _magic = None  # graceful degradation on platforms without libmagic

    for uf in files:
        filename = uf.filename or "document"
        ext = Path(filename).suffix.lower()
        if ext not in allowed:
            raise HTTPException(400, detail=f"File type not allowed: {ext}")
        safe_name = _sanitize_filename(filename)
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO documents (project_id, filename, status, stored_filename) VALUES ($1, $2, $3, $4) RETURNING id, created_at",
                pid,
                filename,
                "processing",
                safe_name,
            )
        doc_id = row["id"]
        created_at = row["created_at"]

        # Stream file into memory, enforcing the size limit during read
        buf = io.BytesIO()
        total_read = 0
        try:
            while True:
                chunk = await uf.read(STREAM_CHUNK_SIZE)
                if not chunk:
                    break
                total_read += len(chunk)
                if total_read > max_bytes:
                    async with pool.acquire() as conn:
                        await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
                    raise HTTPException(
                        400,
                        detail=f"File too large: {filename} (max {settings.upload_max_size_mb}MB)",
                    )
                buf.write(chunk)
        except HTTPException:
            raise
        except Exception as e:
            logger.exception("Upload read failed for doc_id=%s: %s", doc_id, e)
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
            raise HTTPException(500, detail="File upload failed. Please try again.")

        # ── MIME sniff (defend against extension-spoof) ────────────────────────
        if _magic is not None:
            try:
                sniffed = _magic.from_buffer(buf.getvalue()[:8192], mime=True)
            except Exception:
                sniffed = ""
            # For docx/xlsx the sniffer often returns a generic zip — defer
            # the decision to the zip-internals check.
            if ext in (".docx", ".xlsx") and sniffed in _GENERIC_ZIP_MIMES:
                pass  # accept tentatively; zip inspection below is the gate
            else:
                allowed_exts_for_mime = _ALLOWED_MIME.get(sniffed, set())
                if allowed_exts_for_mime and ext not in allowed_exts_for_mime:
                    async with pool.acquire() as conn:
                        await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
                    raise HTTPException(
                        400,
                        detail=(
                            f"File content does not match extension: {filename} "
                            f"(sniffed as {sniffed})"
                        ),
                    )

        # ── Zip-bomb + Office-format authenticity check for docx/xlsx ─────────
        if ext in (".docx", ".xlsx"):
            try:
                import zipfile as _zipfile
                file_bytes_actual = len(buf.getvalue())
                with _zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
                    names = zf.namelist()
                    members = zf.infolist()
                    # Real Office Open XML packages carry this manifest at
                    # the root. Reject anything missing it as not-actually-
                    # a-docx/xlsx (defeats `mv evil.zip evil.docx`).
                    if "[Content_Types].xml" not in names:
                        raise ValueError(
                            "missing [Content_Types].xml — not a valid Office package"
                        )
                    if ext == ".docx" and not any(
                        n.startswith("word/") for n in names
                    ):
                        raise ValueError("docx missing word/ directory")
                    if ext == ".xlsx" and not any(
                        n.startswith("xl/") for n in names
                    ):
                        raise ValueError("xlsx missing xl/ directory")
                    if len(members) > 2000:
                        raise ValueError("archive contains too many members (>2000)")
                    uncompressed_total = sum(m.file_size for m in members)
                    compressed_total = sum(m.compress_size for m in members)
                    # Zip-bomb: compression ratio of the ACTUAL file. Office
                    # docs rarely exceed ~5x; we allow up to 100x to leave
                    # generous headroom but cap absolute uncompressed size.
                    if compressed_total > 0 and (uncompressed_total / max(1, compressed_total)) > 100:
                        raise ValueError(
                            f"compression ratio {uncompressed_total // max(1, compressed_total)}x exceeds 100x"
                        )
                    if uncompressed_total > 250 * 1024 * 1024:
                        raise ValueError("uncompressed size exceeds 250MB")
                    if file_bytes_actual > 0 and uncompressed_total / file_bytes_actual > 100:
                        raise ValueError("uncompressed/file-size ratio exceeds 100x")
            except (_zipfile.BadZipFile, ValueError) as exc:
                async with pool.acquire() as conn:
                    await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
                raise HTTPException(
                    400,
                    detail=f"Rejected suspicious archive {filename}: {exc}",
                )

        await check_file_size_limit(pool, current_user.user_id, total_read)

        # Persist to storage backend (local or S3)
        # Key format: {doc_id}/{safe_name} — doc_id is a UUID, safe_name is sanitized
        try:
            await get_storage().save(f"{doc_id}/{safe_name}", buf.getvalue())
        except Exception as e:
            logger.exception("Upload storage save failed for doc_id=%s: %s", doc_id, e)
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
            raise HTTPException(500, detail="File upload failed. Please try again.")

        await _run_or_defer(background_tasks, _process_document_task, doc_id)
        await increment_document_usage(pool, current_user.user_id)
        result.append(
            DocumentOut(
                id=doc_id,
                name=filename,
                status="processing",
                created_at=created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
                size_bytes=total_read,
                chunks_total=0,
                chunks_embedded=0,
            )
        )
    return result


class DocumentListOut(BaseModel):
    """Paginated list response."""

    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


@router.get("", response_model=DocumentListOut)
async def list_documents(
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    current_user: TokenData = Depends(get_current_user),
) -> DocumentListOut:
    """List documents for a project with pagination. Default project if omitted. Phase 3: includes chunks_total/chunks_embedded."""
    if limit < 1 or limit > 200:
        limit = 50
    if offset < 0:
        offset = 0
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "manage_documents")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)
    upload_root = _upload_root()
    async with pool.acquire() as conn:
        total_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = $1 AND p.user_id = $2""",
            pid, current_user.user_id,
        )
        total = int(total_row["n"]) if total_row else 0
        rows = await conn.fetch(
            """SELECT d.id, d.filename, d.status, d.created_at, d.error_message,
                      d.source_url, d.sync_interval_hours, d.last_synced_at,
                      d.next_sync_at, d.sync_status
               FROM documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = $1 AND p.user_id = $2
               ORDER BY d.created_at DESC LIMIT $3 OFFSET $4""",
            pid, current_user.user_id, limit, offset,
        )
    out: list[DocumentOut] = []
    if rows:
        async with pool.acquire() as conn:
            chunk_counts = await conn.fetch(
                """
                SELECT document_id,
                       count(*) AS total,
                       count(embedding) AS embedded
                FROM chunks
                WHERE document_id = ANY($1::uuid[])
                GROUP BY document_id
                """,
                [r["id"] for r in rows],
            )
        count_by_doc = {(r["document_id"]): (r["total"], r["embedded"]) for r in chunk_counts}
        for r in rows:
            # size_bytes: reads from local filesystem for LocalStorage; returns None for S3
            doc_dir = upload_root / str(r["id"])
            size_bytes = None
            if doc_dir.exists():
                for f in doc_dir.iterdir():
                    if f.is_file():
                        size_bytes = f.stat().st_size
                        break
            chunk_total, embedded = count_by_doc.get(r["id"], (0, 0))
            out.append(
                DocumentOut(
                    id=r["id"],
                    name=r["filename"],
                    status=r["status"],
                    created_at=r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
                    size_bytes=size_bytes,
                    chunks_total=chunk_total,
                    chunks_embedded=embedded,
                    error_message=r.get("error_message"),
                    source_url=r.get("source_url"),
                    sync_interval_hours=r.get("sync_interval_hours"),
                    last_synced_at=r["last_synced_at"].isoformat() if r.get("last_synced_at") else None,
                    next_sync_at=r["next_sync_at"].isoformat() if r.get("next_sync_at") else None,
                    sync_status=r.get("sync_status") or "none",
                )
            )
    return DocumentListOut(items=out, total=total, limit=limit, offset=offset)


_PREVIEW_CHUNKS_PER_PAGE = 50
_PREVIEW_TEXT_LIMIT = 50_000


class ChunkPreview(BaseModel):
    chunk_index: int
    text: str
    has_embedding: bool


class ParsingInfo(BaseModel):
    format: str
    word_count: int
    pages: int | None = None
    rows: int | None = None


class DocumentPreviewOut(BaseModel):
    parsed_text: str          # First 50,000 chars of reconstructed text (chunks joined)
    chunks: list[ChunkPreview]  # One page of chunks (50 per page)
    total_chunks: int
    page: int
    parsing_info: ParsingInfo


@router.get("/{document_id}/preview", response_model=DocumentPreviewOut)
async def preview_document(
    document_id: UUID,
    page: int = 0,
    current_user: TokenData = Depends(get_current_user),
) -> DocumentPreviewOut:
    """
    Return the parsed text and chunk list for a document.

    - parsed_text: first 50,000 characters reconstructed by joining all chunks in order
    - chunks: paginated list (50 per page) with embedding status
    - parsing_info: format, word count, and format-specific metadata
    """
    if page < 0:
        page = 0
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())

    async with pool.acquire() as conn:
        doc_row = await conn.fetchrow(
            """SELECT d.filename
               FROM documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
    if not doc_row:
        raise HTTPException(404, detail="Document not found")

    async with pool.acquire() as conn:
        all_rows = await conn.fetch(
            """SELECT chunk_index, text, (embedding IS NOT NULL) AS has_embedding
               FROM chunks
               WHERE document_id = $1
               ORDER BY chunk_index""",
            document_id,
        )

    total_chunks = len(all_rows)

    # Reconstruct full text by joining chunks; truncate for response
    full_text = "\n\n".join(r["text"] for r in all_rows)
    parsed_text = full_text[:_PREVIEW_TEXT_LIMIT]

    # Parsing metadata derived from filename + text content
    filename = doc_row["filename"] or ""
    ext = Path(filename).suffix.lower().lstrip(".")
    word_count = len(full_text.split())
    csv_rows: int | None = None
    if ext == "csv":
        csv_rows = max(1, full_text.count("\n"))

    parsing_info = ParsingInfo(
        format=ext.upper() if ext else "Unknown",
        word_count=word_count,
        rows=csv_rows,
    )

    # Paginate chunks for the chunks tab
    offset = page * _PREVIEW_CHUNKS_PER_PAGE
    page_rows = all_rows[offset : offset + _PREVIEW_CHUNKS_PER_PAGE]
    chunks = [
        ChunkPreview(
            chunk_index=r["chunk_index"],
            text=r["text"],
            has_embedding=bool(r["has_embedding"]),
        )
        for r in page_rows
    ]

    return DocumentPreviewOut(
        parsed_text=parsed_text,
        chunks=chunks,
        total_chunks=total_chunks,
        page=page,
        parsing_info=parsing_info,
    )


@router.delete("/{document_id}", status_code=204, response_class=Response)
async def delete_document(
    document_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Delete a document, its stored file, and its chunks (cascade)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())
    async with pool.acquire() as conn:
        deleted = await conn.execute(
            """DELETE FROM documents d USING projects p
               WHERE d.id = $1 AND d.project_id = p.id AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
    if int(deleted.split()[-1]) == 0:
        raise HTTPException(404, detail="Document not found")
    await get_storage().delete_prefix(f"{document_id}/")
    return Response(status_code=204)


class ReembedIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=2_000_000)


@router.post("/{document_id}/reembed", response_model=DocumentOut)
async def reembed_document(
    document_id: UUID,
    body: ReembedIn,
    current_user: TokenData = Depends(get_current_user),
) -> DocumentOut:
    """Replace a document's content with user-edited text, then re-chunk and
    re-embed so the chatbot immediately answers from the updated content. The
    old chunks + embeddings are deleted and regenerated from the new text. Used
    by the in-dashboard parsed-text editor on the Training page.
    """
    import asyncio

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT d.id, d.filename, d.project_id, d.created_at
               FROM documents d JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Document not found")
    await check_project_permission(pool, current_user.user_id, row["project_id"], "manage_documents")

    text = (body.text or "").strip()
    chunks = await asyncio.to_thread(chunk_text, text)
    if not chunks:
        raise HTTPException(400, detail="The edited text is empty — add some content before saving.")

    # Atomically swap chunks (same transaction pattern as the upload pipeline),
    # then re-embed. DELETE + INSERT is atomic so a crash leaves the prior state.
    chunk_rows = [(document_id, c, i) for i, c in enumerate(chunks)]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM chunks WHERE document_id = $1", document_id)
            await conn.executemany(
                "INSERT INTO chunks (document_id, text, chunk_index) VALUES ($1, $2, $3)",
                chunk_rows,
            )
            await conn.execute(
                "UPDATE documents SET status = 'embedding', embedded_chunks = 0,"
                " error_message = NULL, updated_at = now() WHERE id = $1",
                document_id,
            )

    # Re-embed synchronously so this returns only once the bot is actually using
    # the new content (the editor shows a progress state during the request).
    await _embed_document_task(document_id)

    # Invalidate cached answers so the bot serves the edited content immediately.
    try:
        await query_cache.adelete_prefix(f"q:{row['project_id']}:")
        from server.semantic_cache import bump_kb_version
        bump_kb_version(row["project_id"])
    except Exception:
        logger.warning("reembed: cache invalidation failed for project %s", row["project_id"])

    async with pool.acquire() as conn:
        d = await conn.fetchrow(
            """SELECT status,
                      (SELECT count(*) FROM chunks WHERE document_id = $1) AS total,
                      (SELECT count(*) FROM chunks WHERE document_id = $1 AND embedding IS NOT NULL) AS embedded
               FROM documents WHERE id = $1""",
            document_id,
        )
    return DocumentOut(
        id=row["id"],
        name=row["filename"],
        status=d["status"],
        created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
        chunks_total=int(d["total"] or 0),
        chunks_embedded=int(d["embedded"] or 0),
    )


@router.post("/{document_id}/reprocess", response_model=DocumentOut)
async def reprocess_document(
    document_id: UUID,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(get_current_user),
) -> DocumentOut:
    """Re-run parsing and chunking for an existing document."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())
    async with pool.acquire() as conn:
        # Verify ownership before reprocessing
        row = await conn.fetchrow(
            """SELECT d.id, d.filename, d.status, d.created_at, d.error_message,
                      d.reprocess_count, d.embedded_chunks, d.stored_filename
               FROM documents d JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
        if not row:
            raise HTTPException(404, detail="Document not found")

    stored_filename = row.get("stored_filename")
    if not stored_filename or not await get_storage().exists(f"{document_id}/{stored_filename}"):
        raise HTTPException(404, detail="Document or file not found")

    async with pool.acquire() as conn:
        new_reprocess_count = (row["reprocess_count"] or 0) + 1
        await conn.execute(
            "UPDATE documents SET status = $1, updated_at = now(), error_message = NULL,"
            " reprocess_count = $2, embedded_chunks = 0 WHERE id = $3",
            "processing", new_reprocess_count, document_id,
        )

    # Always re-parse, re-chunk, and re-embed from scratch on reprocess
    await _run_or_defer(background_tasks, _process_document_task, document_id)

    return DocumentOut(
        id=row["id"],
        name=row["filename"],
        status="processing",
        created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
        size_bytes=None,
        chunks_total=0,
        chunks_embedded=0,
        error_message=None,
    )


# ── URL / sitemap scraping ────────────────────────────────────────────────────

class ScrapeIn(BaseModel):
    project_id: UUID
    url: str
    mode: str = "single"  # "single" | "sitemap"
    sync_interval_hours: int | None = None  # None=no sync; allowed: 6,12,24,48,72,168


async def _sync_document(doc_id: UUID, source_url: str) -> None:
    """
    Re-scrape source_url for an existing document.
    - If content is unchanged: just update sync timestamps.
    - If content changed: reprocess the document from scratch, then update sync timestamps.
    """
    from server.scraping import scrape_single_url

    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("_sync_document: no database pool for doc_id=%s", doc_id)
        return

    try:
        text = await scrape_single_url(source_url)
    except Exception as e:
        logger.exception("_sync_document: scrape failed for %s: %s", source_url, e)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET sync_status = 'error', updated_at = now() WHERE id = $1",
                doc_id,
            )
        return

    content_hash = hashlib.sha256(text.encode()).hexdigest()

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT content_hash, sync_interval_hours FROM documents WHERE id = $1", doc_id
        )
    if not row:
        return

    interval_h = row.get("sync_interval_hours")

    if row["content_hash"] == content_hash:
        # No change — update sync timestamps only
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE documents SET
                       sync_status = 'synced',
                       last_synced_at = now(),
                       next_sync_at = CASE WHEN $2::int IS NOT NULL
                                           THEN now() + ($2::text || ' hours')::interval
                                           ELSE NULL END,
                       updated_at = now()
                   WHERE id = $1""",
                doc_id, interval_h,
            )
        logger.info("_sync_document: content unchanged for doc_id=%s", doc_id)
        return

    # Content changed — persist new hash and re-run the full pipeline
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE documents SET content_hash = $2, updated_at = now() WHERE id = $1",
            doc_id, content_hash,
        )

    await _scrape_and_process(doc_id, text)

    # Mark sync complete now that reprocessing finished
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE documents SET
                   sync_status = 'synced',
                   last_synced_at = now(),
                   next_sync_at = CASE WHEN $2::int IS NOT NULL
                                       THEN now() + ($2::text || ' hours')::interval
                                       ELSE NULL END,
                   updated_at = now()
               WHERE id = $1""",
            doc_id, interval_h,
        )
    logger.info("_sync_document: content changed, reprocessed doc_id=%s", doc_id)


async def _scrape_and_process(doc_id: UUID, text: str) -> None:
    """Save scraped text to storage then run the embed pipeline."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        doc_row = await conn.fetchrow(
            "SELECT stored_filename FROM documents WHERE id = $1", doc_id
        )
    stored_filename = (doc_row["stored_filename"] if doc_row else None) or "scraped.txt"
    await get_storage().save(f"{doc_id}/{stored_filename}", text.encode("utf-8"))
    await _process_document_task(doc_id)


@router.post("/scrape", response_model=list[DocumentOut])
async def scrape_url(
    body: ScrapeIn,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(get_current_user),
) -> list[DocumentOut]:
    """
    Scrape a URL (single page or sitemap) and process each page as a document.
    Returns immediately; processing runs in the background.
    """
    from server.scraping import scrape_single_url, scrape_sitemap
    from urllib.parse import urlparse

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())

    await check_project_permission(pool, current_user.user_id, body.project_id, "manage_documents")
    await check_feature_access(pool, current_user.user_id, "url_scraping")

    url = (body.url or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        raise HTTPException(400, detail="A valid http/https URL is required")

    mode = body.mode if body.mode in ("single", "sitemap") else "single"

    # Validate sync interval against plan limits
    sync_interval = body.sync_interval_hours
    if sync_interval is not None:
        from server.usage import get_plan_for_user
        plan = await get_plan_for_user(pool, current_user.user_id)
        plan_id = plan.get("id", "free")
        # Plan-based minimum sync intervals. Keyed to the plans that actually
        # allow URL scraping (basic+); "growth" was a stale name that 403'd
        # real basic/standard subscribers who CAN scrape.
        _min_interval = {"basic": 24, "standard": 12, "pro": 12, "business": 6, "scale": 6, "enterprise": 6}
        min_h = _min_interval.get(plan_id)
        if min_h is None:
            raise HTTPException(403, detail="Auto-sync is not available on your current plan. Upgrade to Basic or higher.")
        if sync_interval not in (6, 12, 24, 48, 72, 168):
            raise HTTPException(400, detail="sync_interval_hours must be one of: 6, 12, 24, 48, 72, 168")
        if sync_interval < min_h:
            raise HTTPException(400, detail=f"Minimum sync interval for your plan is {min_h} hours.")

    # Fetch page(s) — do this synchronously so errors surface before returning
    try:
        if mode == "single":
            text = await scrape_single_url(url)
            pages = [(url, text)]
        else:
            pages = await scrape_sitemap(url)
    except Exception as e:
        raise HTTPException(422, detail=f"Failed to fetch URL: {e}")

    await check_scrape_limit(pool, current_user.user_id, len(pages))

    if not pages:
        raise HTTPException(422, detail="No content found at the provided URL")

    from server.background import inline_mode

    inline = inline_mode()
    inline_jobs: list = []
    result: list[DocumentOut] = []
    for page_url, page_text in pages:
        parsed = urlparse(page_url)
        filename = (parsed.netloc + parsed.path).strip("/") or parsed.netloc
        filename = re.sub(r"[^\w\-./]", "_", filename)[:200] or "scraped"
        if not filename.endswith(".txt"):
            filename += ".txt"

        content_hash = hashlib.sha256(page_text.encode()).hexdigest()
        sync_status_val = "scheduled" if sync_interval else "none"

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """INSERT INTO documents
                   (project_id, filename, status, stored_filename,
                    source_url, sync_interval_hours, last_synced_at, next_sync_at,
                    sync_status, content_hash)
                   VALUES ($1, $2, $3, $4, $5, $6, NOW(),
                           CASE WHEN $6::int IS NOT NULL
                                THEN NOW() + ($6::text || ' hours')::interval
                                ELSE NULL END,
                           $7, $8)
                   RETURNING id, created_at, next_sync_at""",
                body.project_id, page_url, "processing", filename,
                page_url, sync_interval, sync_status_val, content_hash,
            )
        doc_id = row["id"]
        if inline:
            inline_jobs.append(_scrape_and_process(doc_id, page_text))
        else:
            background_tasks.add_task(_scrape_and_process, doc_id, page_text)
        result.append(DocumentOut(
            id=doc_id,
            name=page_url,
            status="processing",
            created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
            source_url=page_url,
            sync_interval_hours=sync_interval,
            last_synced_at=None,
            next_sync_at=row["next_sync_at"].isoformat() if row.get("next_sync_at") else None,
            sync_status=sync_status_val,
        ))

    if inline_jobs:
        # Serverless host: process every page before returning (the processing
        # semaphore still caps concurrency). A page that outlives the request
        # stays in 'processing' and the recovery sweep picks it up later.
        await _asyncio_for_sem.gather(*inline_jobs, return_exceptions=True)

    return result


class SyncSettingsIn(BaseModel):
    sync_interval_hours: int | None = None  # None clears sync; allowed: 6,12,24,48,72,168


@router.put("/{document_id}/sync-settings", response_model=DocumentOut)
async def update_sync_settings(
    document_id: UUID,
    body: SyncSettingsIn,
    current_user: TokenData = Depends(get_current_user),
) -> DocumentOut:
    """Update auto-sync interval for a URL-scraped document."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT d.id, d.filename, d.status, d.created_at, d.error_message,
                      d.source_url, d.sync_interval_hours, d.last_synced_at,
                      d.next_sync_at, d.sync_status
               FROM documents d JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Document not found")
    if not row.get("source_url"):
        raise HTTPException(400, detail="Auto-sync is only available for URL-scraped documents")

    sync_interval = body.sync_interval_hours
    if sync_interval is not None:
        from server.usage import get_plan_for_user
        plan = await get_plan_for_user(pool, current_user.user_id)
        plan_id = plan.get("id", "free")
        _min_interval = {"growth": 24, "pro": 12, "business": 6, "scale": 6, "enterprise": 6}
        min_h = _min_interval.get(plan_id)
        if min_h is None:
            raise HTTPException(403, detail="Auto-sync is not available on your current plan.")
        if sync_interval not in (6, 12, 24, 48, 72, 168):
            raise HTTPException(400, detail="sync_interval_hours must be one of: 6, 12, 24, 48, 72, 168")
        if sync_interval < min_h:
            raise HTTPException(400, detail=f"Minimum sync interval for your plan is {min_h} hours.")

    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            """UPDATE documents SET
                   sync_interval_hours = $1,
                   next_sync_at = CASE WHEN $1::int IS NOT NULL
                                       THEN NOW() + ($1::text || ' hours')::interval
                                       ELSE NULL END,
                   sync_status = CASE WHEN $1::int IS NOT NULL THEN 'scheduled' ELSE 'none' END,
                   updated_at = NOW()
               WHERE id = $2
               RETURNING id, filename, status, created_at, error_message,
                         source_url, sync_interval_hours, last_synced_at,
                         next_sync_at, sync_status""",
            sync_interval, document_id,
        )

    return DocumentOut(
        id=updated["id"],
        name=updated["filename"],
        status=updated["status"],
        created_at=updated["created_at"].isoformat() if hasattr(updated["created_at"], "isoformat") else str(updated["created_at"]),
        error_message=updated.get("error_message"),
        source_url=updated.get("source_url"),
        sync_interval_hours=updated.get("sync_interval_hours"),
        last_synced_at=updated["last_synced_at"].isoformat() if updated.get("last_synced_at") else None,
        next_sync_at=updated["next_sync_at"].isoformat() if updated.get("next_sync_at") else None,
        sync_status=updated.get("sync_status") or "none",
    )


@router.post("/{document_id}/sync-now")
async def sync_now(
    document_id: UUID,
    background_tasks: BackgroundTasks,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Immediately trigger a re-scrape for a URL document by running it in the background."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT d.id, d.source_url
               FROM documents d JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Document not found")
    if not row.get("source_url"):
        raise HTTPException(400, detail="Document has no source URL to sync")

    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE documents SET sync_status = 'syncing', updated_at = now() WHERE id = $1",
            document_id,
        )

    await _run_or_defer(background_tasks, _sync_document, document_id, row["source_url"])
    return {"status": "syncing"}
