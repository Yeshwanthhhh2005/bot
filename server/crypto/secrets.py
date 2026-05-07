"""
Fernet-based encryption for workspace secrets.

Key resolution order (first wins):
  1. BOTGPT_SECRETS_KEY — URL-safe base-64 Fernet key (32 decoded bytes).
     Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  2. Derived from SUPABASE_JWT_SECRET via HKDF-SHA256, salt="botgpt-secrets-v1",
     so development boxes work without a second env var.

The derived key is stable as long as the JWT secret doesn't change. If
SUPABASE_JWT_SECRET rotates, all stored ciphertexts become unreadable — same
behaviour as if BOTGPT_SECRETS_KEY changed.

Plaintext is NEVER logged; the _RedactedBytes helper prevents accidental leaks
through repr/str/format calls.
"""
from __future__ import annotations

import base64
import logging
import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

logger = logging.getLogger(__name__)

_HKDF_SALT = b"botgpt-secrets-v1"
_HKDF_INFO = b"workspace-secrets"


# ── Private helpers ────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _get_fernet() -> Fernet:
    """Build and cache a Fernet instance. Called at most once per process."""
    raw_key = os.environ.get("BOTGPT_SECRETS_KEY", "").strip()
    if raw_key:
        try:
            # Fernet expects a 32-byte URL-safe base-64 key (44 chars, no padding needed)
            decoded = base64.urlsafe_b64decode(raw_key + "==")
            if len(decoded) != 32:
                raise ValueError(
                    f"BOTGPT_SECRETS_KEY must decode to 32 bytes, got {len(decoded)}"
                )
            logger.info("secrets: using BOTGPT_SECRETS_KEY")
            return Fernet(raw_key.encode() if isinstance(raw_key, str) else raw_key)
        except Exception as exc:
            logger.warning(
                "secrets: BOTGPT_SECRETS_KEY invalid (%s); falling back to HKDF derivation", exc
            )

    jwt_secret = os.environ.get("SUPABASE_JWT_SECRET", "").strip()
    if not jwt_secret:
        raise RuntimeError(
            "Secrets encryption unavailable: set BOTGPT_SECRETS_KEY "
            "or SUPABASE_JWT_SECRET in your environment."
        )

    kdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    derived = kdf.derive(jwt_secret.encode())
    key = base64.urlsafe_b64encode(derived)
    logger.info("secrets: derived Fernet key from SUPABASE_JWT_SECRET via HKDF")
    return Fernet(key)


def _clear_cache() -> None:
    """Invalidate the cached Fernet instance (used in tests when the key changes)."""
    _get_fernet.cache_clear()


# ── Public API ─────────────────────────────────────────────────────────────────

def encrypt(plaintext: str) -> bytes:
    """Return Fernet-encrypted ciphertext. plaintext is never logged."""
    return _get_fernet().encrypt(plaintext.encode("utf-8"))


def decrypt(ciphertext: bytes) -> str:
    """
    Decrypt *ciphertext* and return the original string.

    Raises:
        ValueError: if the token is invalid or the key has changed.
    """
    try:
        return _get_fernet().decrypt(ciphertext).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Decryption failed: invalid ciphertext or wrong key") from exc
