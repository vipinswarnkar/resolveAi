"""File-storage provider interface.

Keys are relative, forward-slash paths such as ``<user_id>/<complaint_id>/<uuid>.pdf``. Providers store bytes and
know nothing about users or complaints; authorisation happens in the service layer before a key is ever used.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable


class StorageError(Exception):
    """A storage backend failed (network, permissions, disk). The message never contains credentials."""


class StorageNotFound(StorageError):
    """The key does not exist."""


class InvalidKey(StorageError):
    """The key is not a safe relative path (traversal, absolute path, empty segment, control characters)."""


def validate_key(key: str) -> str:
    if not key or len(key) > 500 or key.startswith(("/", "\\")) or "\\" in key or "\x00" in key:
        raise InvalidKey("Invalid storage key")
    parts = key.split("/")
    if any(p in ("", ".", "..") or any(ord(c) < 32 for c in p) for p in parts):
        raise InvalidKey("Invalid storage key")
    return key


@runtime_checkable
class FileStorage(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None: ...

    def get(self, key: str) -> bytes: ...

    def stream(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]: ...

    def exists(self, key: str) -> bool: ...

    def delete(self, key: str) -> None:
        """Idempotent: deleting a missing key is not an error."""

    def check(self) -> None:
        """Raise StorageError if the backend is unusable. Used by the readiness probe."""
