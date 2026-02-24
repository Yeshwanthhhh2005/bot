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

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from server.chunking import chunk_text
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.parsing import parse_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"])

# Default project (same as schema seed)
DEFAULT_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".csv", ".txt"}


def _upload_root() -> Path:
    root = Path(__file__).resolve().parent.parent.parent
    return root / get_settings().uploads_dir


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
    async with (await pool.acquire()) as conn:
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


async def _process_document_task(doc_id: UUID) -> None:
    """Background: parse file, chunk, insert chunks, set document status done/error."""
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("process_document: no database pool")
        return
    upload_root = _upload_root()
    doc_dir = upload_root / str(doc_id)
    if not doc_dir.exists():
        await _set_status(pool, doc_id, "error", "File not found")
        return
    try:
        doc_dir_resolved = doc_dir.resolve()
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
        text = parse_document(path, suffix)
    except Exception as e:
        logger.exception(
            "parse_document failed doc_id=%s path=%s error=%s",
            doc_id,
            path,
            e,
            extra={"doc_id": str(doc_id)},
        )
        await _set_status(pool, doc_id, "error", "Parse failed")
        return
    chunks = chunk_text(text)
    async with (await pool.acquire()) as conn:
        await conn.execute("DELETE FROM chunks WHERE document_id = $1", doc_id)
        for i, c in enumerate(chunks):
            await conn.execute(
                "INSERT INTO chunks (document_id, text, chunk_index) VALUES ($1, $2, $3)",
                doc_id,
                c,
                i,
            )
        await conn.execute(
            "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
            "embedding",
            doc_id,
        )
    logger.info("process_document done: doc_id=%s chunks=%s", doc_id, len(chunks))
    await _embed_document_task(doc_id)


async def _embed_document_task(doc_id: UUID) -> None:
    """Phase 3: embed all chunks for a document, then set status done. Batches and retries."""
    import time
    t0 = time.monotonic()
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("embed_document: no database pool")
        return
    settings = get_settings()
    batch_size = getattr(settings, "embedding_batch_size", 50) or 50
    async with (await pool.acquire()) as conn:
        rows = await conn.fetch(
            "SELECT id, text FROM chunks WHERE document_id = $1 AND embedding IS NULL ORDER BY chunk_index",
            doc_id,
        )
    if not rows:
        async with (await pool.acquire()) as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
                "done",
                doc_id,
            )
        logger.info("embed_document: no chunks to embed doc_id=%s", doc_id)
        return
    try:
        for i in range(0, len(rows), batch_size):
            batch = rows[i : i + batch_size]
            texts = [r["text"] for r in batch]
            vectors = get_embeddings_batch(texts)
            # Single transaction per batch for performance and consistency
            async with (await pool.acquire()) as conn:
                async with conn.transaction():
                    for row, vec in zip(batch, vectors):
                        await conn.execute(
                            "UPDATE chunks SET embedding = $1 WHERE id = $2",
                            vec,
                            row["id"],
                        )
        async with (await pool.acquire()) as conn:
            await conn.execute(
                "UPDATE documents SET status = $1, updated_at = now() WHERE id = $2",
                "done",
                doc_id,
            )
        elapsed = time.monotonic() - t0
        logger.info("embed_document done: doc_id=%s chunks=%s elapsed=%.2fs", doc_id, len(rows), elapsed)
    except Exception as e:
        logger.exception("embed_document failed for %s: %s", doc_id, e)
        await _set_status(pool, doc_id, "error", "Embedding failed")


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
    pid = project_id or DEFAULT_PROJECT_ID
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(
            503,
            detail="Database not available. Add DATABASE_URL to .env in the project root (Neon or Postgres connection string) and restart the server.",
        )

    # Chunk size for streaming write (avoid loading entire file into memory)
    STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB

    result: list[DocumentOut] = []
    for uf in files:
        filename = uf.filename or "document"
        ext = Path(filename).suffix.lower()
        if ext not in allowed:
            raise HTTPException(400, detail=f"File type not allowed: {ext}")
        safe_name = _sanitize_filename(filename)
        async with (await pool.acquire()) as conn:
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
                        async with (await pool.acquire()) as conn:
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
            async with (await pool.acquire()) as conn:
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
) -> DocumentListOut:
    """List documents for a project with pagination. Default project if omitted. Phase 3: includes chunks_total/chunks_embedded."""
    if limit < 1 or limit > 200:
        limit = 50
    if offset < 0:
        offset = 0
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(
            503,
            detail="Database not available. Add DATABASE_URL to .env in the project root (Neon or Postgres connection string) and restart the server.",
        )
    pid = project_id or DEFAULT_PROJECT_ID
    upload_root = _upload_root()
    async with (await pool.acquire()) as conn:
        total_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM documents WHERE project_id = $1",
            pid,
        )
        total = int(total_row["n"]) if total_row else 0
        rows = await conn.fetch(
            """SELECT id, filename, status, created_at, error_message FROM documents
               WHERE project_id = $1 ORDER BY created_at DESC LIMIT $2 OFFSET $3""",
            pid,
            limit,
            offset,
        )
    out: list[DocumentOut] = []
    if rows:
        async with (await pool.acquire()) as conn:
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
async def delete_document(document_id: UUID) -> Response:
    """Delete a document, its file(s) on disk, and its chunks (cascade)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(
            503,
            detail="Database not available. Add DATABASE_URL to .env in the project root (Neon or Postgres connection string) and restart the server.",
        )
    async with (await pool.acquire()) as conn:
        deleted = await conn.execute("DELETE FROM documents WHERE id = $1", document_id)
    if deleted == "DELETE 0":
        raise HTTPException(404, detail="Document not found")
    doc_dir = _upload_root() / str(document_id)
    if doc_dir.exists():
        shutil.rmtree(doc_dir, ignore_errors=True)
    return Response(status_code=204)


@router.post("/{document_id}/reprocess", response_model=DocumentOut)
async def reprocess_document(document_id: UUID, background_tasks: BackgroundTasks) -> DocumentOut:
    """Re-run parsing and chunking for an existing document."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(
            503,
            detail="Database not available. Add DATABASE_URL to .env in the project root (Neon or Postgres connection string) and restart the server.",
        )
    upload_root = _upload_root()
    doc_dir = upload_root / str(document_id)
    if not doc_dir.exists():
        raise HTTPException(404, detail="Document or file not found")
    async with (await pool.acquire()) as conn:
        await conn.execute(
            "UPDATE documents SET status = $1, updated_at = now(), error_message = NULL WHERE id = $2",
            "processing",
            document_id,
        )
        row = await conn.fetchrow(
            "SELECT id, filename, status, created_at, error_message FROM documents WHERE id = $1",
            document_id,
        )
    if not row:
        raise HTTPException(404, detail="Document not found")
    background_tasks.add_task(_process_document_task, document_id)
    return DocumentOut(
        id=row["id"],
        name=row["filename"],
        status="processing",
        created_at=row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
        size_bytes=None,
        chunks_total=0,
        chunks_embedded=0,
        error_message=row.get("error_message"),
    )
