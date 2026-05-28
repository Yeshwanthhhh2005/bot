"""
File storage abstraction — local filesystem or S3-compatible (AWS S3, Cloudflare R2, MinIO).

Backend selected via STORAGE_BACKEND: "local" (default) or "s3".

S3 note: boto3 is synchronous. Every S3 method here runs the boto3 call inside
asyncio.get_running_loop().run_in_executor() so it never blocks the event loop.
If you need true async S3, swap boto3 for aiobotocore.
"""
from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import shutil
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)

_DEFAULT_CONTENT_TYPE = "application/octet-stream"


def _guess_content_type(key: str) -> str:
    """Infer MIME type from the storage key (filename extension)."""
    ct, _ = mimetypes.guess_type(key)
    return ct or _DEFAULT_CONTENT_TYPE


# ── Protocol ──────────────────────────────────────────────────────────────────

class StorageBackend(Protocol):
    async def save(self, key: str, data: bytes, content_type: str | None = None) -> None: ...
    async def read(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def delete_prefix(self, prefix: str) -> None: ...
    async def exists(self, key: str) -> bool: ...
    async def presigned_url(self, key: str, expires_in: int = 3600) -> str | None: ...


# ── Local filesystem ──────────────────────────────────────────────────────────

class LocalStorage:
    """Store files on the local filesystem.

    Simple and zero-config, but data is lost if the container is replaced.
    Use S3-compatible storage in production.
    """

    def __init__(self, base_dir: str = "uploads"):
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)

    async def save(self, key: str, data: bytes, _content_type: str | None = None) -> None:
        path = self._base / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def read(self, key: str) -> bytes:
        return (self._base / key).read_bytes()

    async def delete(self, key: str) -> None:
        path = self._base / key
        if path.exists():
            path.unlink()

    async def delete_prefix(self, prefix: str) -> None:
        path = self._base / prefix
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)

    async def exists(self, key: str) -> bool:
        return (self._base / key).exists()

    async def presigned_url(self, _key: str, _expires_in: int = 3600) -> str | None:
        """Local storage does not support presigned URLs; returns None."""
        return None


# ── S3-compatible storage ─────────────────────────────────────────────────────

class S3Storage:
    """Store files in any S3-compatible service: AWS S3, Cloudflare R2, MinIO.

    Required env vars: S3_BUCKET, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY.
    Optional:
      S3_REGION        — default "us-east-1" (ignored by R2)
      S3_ENDPOINT_URL  — set for R2/MinIO (e.g. https://<id>.r2.cloudflarestorage.com)

    All boto3 operations run in a thread executor so they never block the event loop.
    """

    def __init__(self) -> None:
        import boto3
        import botocore.config

        self._bucket = os.environ.get("S3_BUCKET", "").strip()
        if not self._bucket:
            raise ValueError(
                "S3_BUCKET environment variable is required when STORAGE_BACKEND=s3"
            )

        endpoint = os.environ.get("S3_ENDPOINT_URL", "").strip()

        # Non-AWS S3-compatible providers (GCS, Cloudflare R2, MinIO) require
        # path-style addressing — https://endpoint/BUCKET/key, not the default
        # virtual-hosted https://BUCKET.endpoint/key. Force it whenever a
        # custom endpoint is set, otherwise GCS rejects PutObject with
        # SignatureDoesNotMatch. AWS S3 supports both, so this override is
        # harmless when no endpoint is set.
        config_kwargs: dict = {"retries": {"max_attempts": 3, "mode": "adaptive"}}
        if endpoint:
            config_kwargs["s3"] = {"addressing_style": "path"}

        # GCS's S3-compat layer rejects signatures generated with region
        # 'auto' (it's an R2-ism that confuses botocore's SigV4). Coerce
        # any non-AWS value that looks suspect back to us-east-1, which
        # both GCS and R2 accept. AWS-side deploys keep whatever region
        # the operator sets.
        region = (os.environ.get("S3_REGION") or "us-east-1").strip()
        if region.lower() in {"auto", ""}:
            region = "us-east-1"

        kwargs: dict = {
            "region_name": region,
            "config": botocore.config.Config(**config_kwargs),
        }
        if endpoint:
            kwargs["endpoint_url"] = endpoint

        access_key = os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
        secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
        if access_key and secret_key:
            kwargs["aws_access_key_id"] = access_key
            kwargs["aws_secret_access_key"] = secret_key

        self._client = boto3.client("s3", **kwargs)
        logger.info("S3Storage: bucket=%s endpoint=%s", self._bucket, endpoint or "AWS")

    async def _run(self, func):
        """Run a synchronous boto3 call in a thread so the event loop stays free."""
        return await asyncio.get_running_loop().run_in_executor(None, func)

    async def save(self, key: str, data: bytes, content_type: str | None = None) -> None:
        """Upload bytes to S3 with correct ContentType (detected from key extension)."""
        ct = content_type or _guess_content_type(key)
        await self._run(
            lambda: self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=ct,
            )
        )

    async def read(self, key: str) -> bytes:
        """Download an object and return its full contents as bytes."""
        def _do() -> bytes:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()

        return await self._run(_do)

    async def delete(self, key: str) -> None:
        """Delete a single object. S3 delete_object is idempotent (no error if missing)."""
        await self._run(
            lambda: self._client.delete_object(Bucket=self._bucket, Key=key)
        )

    async def delete_prefix(self, prefix: str) -> None:
        """Delete all objects whose key starts with `prefix` (paginated batch delete)."""
        def _do() -> None:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
                objects = page.get("Contents", [])
                if objects:
                    self._client.delete_objects(
                        Bucket=self._bucket,
                        Delete={"Objects": [{"Key": o["Key"]} for o in objects]},
                    )

        await self._run(_do)

    async def exists(self, key: str) -> bool:
        """Return True if the object exists. Uses head_object (no data transfer)."""
        import botocore.exceptions

        try:
            await self._run(
                lambda: self._client.head_object(Bucket=self._bucket, Key=key)
            )
            return True
        except botocore.exceptions.ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("404", "NoSuchKey"):
                return False
            raise  # permission error or other unexpected condition

    async def presigned_url(self, key: str, expires_in: int = 3600) -> str | None:
        """Return a presigned GET URL valid for `expires_in` seconds.

        Works with AWS S3 and Cloudflare R2 (when using S3-compatible credentials).
        Returns None on failure so callers can fall back gracefully.
        """
        try:
            url: str = await self._run(
                lambda: self._client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self._bucket, "Key": key},
                    ExpiresIn=expires_in,
                )
            )
            return url
        except Exception:
            logger.exception("presigned_url failed for key=%s", key)
            return None


# ── Singleton ─────────────────────────────────────────────────────────────────

_storage: StorageBackend | None = None


def get_storage() -> StorageBackend:
    global _storage
    if _storage is None:
        from server.config import get_settings
        s = get_settings()
        backend = (getattr(s, "storage_backend", "") or "local").lower()
        if backend == "s3":
            _storage = S3Storage()
        else:
            uploads_dir = getattr(s, "uploads_dir", "uploads") or "uploads"
            _storage = LocalStorage(uploads_dir)
            logger.info("Storage backend: local filesystem (%s/)", uploads_dir)
    return _storage
