"""
Documents API: upload, list, delete, and background parsing/chunking (Phase 2).
Phase 7: Async background processing — parse and embed run via FastAPI BackgroundTasks so upload returns immediately; frontend polls for status. For scale, consider Celery/Redis.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.cache import query_cache
from server.chunking import chunk_text
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.parsing import parse_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"])

async def _get_user_default_project(pool, user_id: UUID) -> UUID:
    """Return the user's first project. Raises 400 if the user has no projects yet."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE user_id = $1 ORDER BY created_at ASC LIMIT 1",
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

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".csv", ".txt", ".xlsx", ".md", ".html", ".htm", ".json"}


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
    """
    import asyncio
    MAX_RETRIES = 3
    logger.info("process_document start: doc_id=%s attempt=%s", doc_id, _attempt)
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("process_document: no database pool")
        return
    upload_root = _upload_root()
    doc_dir = upload_root / str(doc_id)
    if not doc_dir.exists():
        logger.warning("process_document: file not found doc_id=%s path=%s", doc_id, doc_dir)
        await _set_status(pool, doc_id, "error", "File not found")
        return
    try:
        upload_root_resolved = upload_root.resolve()
    except OSError:
        await _set_status(pool, doc_id, "error", "File access error")
        return
    files = [f for f in doc_dir.iterdir() if f.is_file()]
    if not files:
        await _set_status(pool, doc_id, "error", "File not found")
        return
    path = files[0]
    try:
        path_resolved = path.resolve()
        if os.path.commonpath([str(path_resolved), str(upload_root_resolved)]) != str(upload_root_resolved):
            await _set_status(pool, doc_id, "error", "Invalid path")
            return
    except (OSError, ValueError):
        await _set_status(pool, doc_id, "error", "File access error")
        return
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        await _set_status(pool, doc_id, "error", "Unsupported format")
        return
    try:
        logger.info("process_document parsing: doc_id=%s path=%s", doc_id, path.name)
        text = await asyncio.to_thread(parse_document, path, suffix)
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
            await _set_status(pool, doc_id, final_status, "Parse failed")
        return
    chunks = await asyncio.to_thread(chunk_text, text)
    logger.info("process_document chunking done: doc_id=%s chunks=%s", doc_id, len(chunks))
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM chunks WHERE document_id = $1", doc_id)
        for i, c in enumerate(chunks):
            await conn.execute(
                "INSERT INTO chunks (document_id, text, chunk_index) VALUES ($1, $2, $3)",
                doc_id, c, i,
            )
        await conn.execute(
            "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
            "embedding", doc_id,
        )
    logger.info("process_document done: doc_id=%s chunks=%s", doc_id, len(chunks))
    await _embed_document_task(doc_id)


async def _embed_document_task(doc_id: UUID) -> None:
    """Phase 3: embed all chunks for a document, then set status done. Batches and retries."""
    import asyncio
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
            # Single transaction per batch for performance and consistency
            async with pool.acquire() as conn:
                async with conn.transaction():
                    for row, vec in zip(batch, vectors):
                        await conn.execute(
                            "UPDATE chunks SET embedding = $1 WHERE id = $2",
                            vec,
                            row["id"],
                        )
            # Track progress so a resume can skip already-embedded chunks
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE documents SET embedded_chunks = embedded_chunks + $1, updated_at = now() WHERE id = $2",
                    len(batch),
                    doc_id,
                )
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
                "done",
                doc_id,
            )
            # Fetch project_id so we can invalidate the query cache for this project
            proj_row = await conn.fetchrow("SELECT project_id FROM documents WHERE id = $1", doc_id)
        if proj_row:
            query_cache.delete_prefix("q:")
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


class DocumentOut(BaseModel):
    id: UUID
    name: str
    status: str
    created_at: str
    size_bytes: int | None = None
    chunks_total: int = 0
    chunks_embedded: int = 0
    error_message: str | None = None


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
    upload_root = _upload_root()
    upload_root.mkdir(parents=True, exist_ok=True)
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail=_db_unavailable_detail())
    if project_id:
        await _verify_project_ownership(pool, project_id, current_user.user_id)
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    # Chunk size for streaming write (avoid loading entire file into memory)
    STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB

    result: list[DocumentOut] = []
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
        doc_dir = upload_root / str(doc_id)
        doc_dir.mkdir(parents=True, exist_ok=True)
        out_path = doc_dir / safe_name
        # A2: Validate path is under upload_root BEFORE writing (defense-in-depth)
        try:
            if os.path.commonpath([str(out_path.resolve()), str(upload_root.resolve())]) != str(upload_root.resolve()):
                shutil.rmtree(doc_dir, ignore_errors=True)
                async with pool.acquire() as conn:
                    await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
                raise HTTPException(400, detail="Invalid file path")
        except HTTPException:
            raise
        except OSError:
            pass
        try:
            total_read = 0
            with open(out_path, "wb") as f:
                while True:
                    chunk = await uf.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        f.close()
                        shutil.rmtree(doc_dir, ignore_errors=True)
                        async with pool.acquire() as conn:
                            await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
                        raise HTTPException(
                            400,
                            detail=f"File too large: {filename} (max {settings.upload_max_size_mb}MB)",
                        )
                    f.write(chunk)
        except HTTPException:
            raise
        except Exception as e:
            logger.exception("Upload write failed for doc_id=%s: %s", doc_id, e)
            shutil.rmtree(doc_dir, ignore_errors=True)
            async with pool.acquire() as conn:
                await conn.execute("DELETE FROM documents WHERE id = $1", doc_id)
            raise HTTPException(500, detail="File upload failed. Please try again.")
        background_tasks.add_task(_process_document_task, doc_id)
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
        await _verify_project_ownership(pool, project_id, current_user.user_id)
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
            """SELECT d.id, d.filename, d.status, d.created_at, d.error_message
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
                )
            )
    return DocumentListOut(items=out, total=total, limit=limit, offset=offset)


@router.delete("/{document_id}", status_code=204, response_class=Response)
async def delete_document(
    document_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Delete a document, its file(s) on disk, and its chunks (cascade)."""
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
    doc_dir = _upload_root() / str(document_id)
    if doc_dir.exists():
        shutil.rmtree(doc_dir, ignore_errors=True)
    return Response(status_code=204)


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
    upload_root = _upload_root()
    doc_dir = upload_root / str(document_id)
    if not doc_dir.exists():
        raise HTTPException(404, detail="Document or file not found")
    async with pool.acquire() as conn:
        # Verify ownership before reprocessing
        row = await conn.fetchrow(
            """SELECT d.id, d.filename, d.status, d.created_at, d.error_message,
                      d.reprocess_count, d.embedded_chunks
               FROM documents d JOIN projects p ON p.id = d.project_id
               WHERE d.id = $1 AND p.user_id = $2""",
            document_id, current_user.user_id,
        )
        if not row:
            raise HTTPException(404, detail="Document not found")

        new_reprocess_count = (row["reprocess_count"] or 0) + 1
        await conn.execute(
            "UPDATE documents SET status = $1, updated_at = now(), error_message = NULL,"
            " reprocess_count = $2 WHERE id = $3",
            "processing", new_reprocess_count, document_id,
        )

    # If some chunks are already embedded, skip parse/chunk and resume embedding only
    already_embedded = row["embedded_chunks"] or 0
    if already_embedded > 0:
        logger.info(
            "reprocess_document: resuming embedding from chunk %d for doc_id=%s",
            already_embedded, document_id,
        )
        background_tasks.add_task(_embed_document_task, document_id)
    else:
        background_tasks.add_task(_process_document_task, document_id)

    return DocumentOut(
        id=row["id"],
        name=row["filename"],
        status="processing",
        created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
        size_bytes=None,
        chunks_total=0,
        chunks_embedded=already_embedded,
        error_message=row.get("error_message"),
    )


# ── URL / sitemap scraping ────────────────────────────────────────────────────

class ScrapeIn(BaseModel):
    project_id: UUID
    url: str
    mode: str = "single"  # "single" | "sitemap"


async def _scrape_and_process(doc_id: UUID, text: str) -> None:
    """Save scraped text to disk then run the embed pipeline."""
    import asyncio
    upload_root = _upload_root()
    doc_dir = upload_root / str(doc_id)
    doc_dir.mkdir(parents=True, exist_ok=True)
    out_path = doc_dir / "scraped.txt"
    await asyncio.to_thread(out_path.write_text, text, "utf-8")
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

    await _verify_project_ownership(pool, body.project_id, current_user.user_id)

    url = (body.url or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        raise HTTPException(400, detail="A valid http/https URL is required")

    mode = body.mode if body.mode in ("single", "sitemap") else "single"

    # Fetch page(s) — do this synchronously so errors surface before returning
    try:
        if mode == "single":
            text = await scrape_single_url(url)
            pages = [(url, text)]
        else:
            pages = await scrape_sitemap(url)
    except Exception as e:
        raise HTTPException(422, detail=f"Failed to fetch URL: {e}")

    if not pages:
        raise HTTPException(422, detail="No content found at the provided URL")

    result: list[DocumentOut] = []
    for page_url, page_text in pages:
        parsed = urlparse(page_url)
        filename = (parsed.netloc + parsed.path).strip("/") or parsed.netloc
        filename = re.sub(r"[^\w\-./]", "_", filename)[:200] or "scraped"
        if not filename.endswith(".txt"):
            filename += ".txt"

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO documents (project_id, filename, status, stored_filename)"
                " VALUES ($1, $2, $3, $4) RETURNING id, created_at",
                body.project_id, page_url, "processing", filename,
            )
        doc_id = row["id"]
        background_tasks.add_task(_scrape_and_process, doc_id, page_text)
        result.append(DocumentOut(
            id=doc_id,
            name=page_url,
            status="processing",
            created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
        ))

    return result
