"""Storage provider selection. ``get_storage()`` is cached per process; tests use ``set_override``."""
from __future__ import annotations

from app.core.config import get_settings
from app.storage.base import FileStorage, InvalidKey, StorageError, StorageNotFound

__all__ = ["FileStorage", "InvalidKey", "StorageError", "StorageNotFound", "get_storage", "set_override", "clear_override"]

_override: FileStorage | None = None
_cached: tuple[tuple, FileStorage] | None = None


def set_override(storage: FileStorage) -> None:
    global _override
    _override = storage


def clear_override() -> None:
    global _override, _cached
    _override = None
    _cached = None


def _build() -> FileStorage:
    s = get_settings()
    if s.storage_backend == "s3":
        from app.storage.s3 import S3Storage

        inner: FileStorage = S3Storage(
            s.s3_bucket, prefix=s.s3_prefix, region=s.s3_region or None, endpoint_url=s.s3_endpoint_url or None,
            access_key_id=s.s3_access_key_id or None,
            secret_access_key=s.s3_secret_access_key or None,
            sse=s.s3_sse, kms_key_id=s.s3_kms_key_id or None, addressing_style=s.s3_addressing_style)
    elif s.storage_backend == "database":
        from app.storage.database import DatabaseStorage

        inner = DatabaseStorage()
    else:
        from app.storage.local import LocalStorage

        inner = LocalStorage(s.storage_path)
    if s.storage_encryption_keys:
        from app.storage.crypto import EncryptedStorage, parse_keys

        return EncryptedStorage(inner, parse_keys(s.storage_encryption_keys))
    return inner


def get_storage() -> FileStorage:
    global _cached
    if _override is not None:
        return _override
    s = get_settings()
    sig = (s.storage_backend, str(s.storage_dir), s.s3_bucket, s.s3_prefix, s.s3_endpoint_url, s.s3_region,
           s.storage_encryption_keys, s.database_storage_max_mb)
    if _cached is None or _cached[0] != sig:
        _cached = (sig, _build())
    return _cached[1]
