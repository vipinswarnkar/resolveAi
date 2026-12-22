"""Optional application-level encryption at rest, wrapped around any storage backend.

Uses Fernet (AES-128-CBC + HMAC-SHA256, authenticated) from the ``cryptography`` package. ``STORAGE_ENCRYPTION_KEYS``
is a comma-separated list of Fernet keys: the first encrypts, all of them can decrypt, so keys can be rotated by
prepending a new one. Files written before encryption was enabled are returned as-is (they carry no magic prefix),
so enabling it does not break existing uploads. This protects against a leaked bucket or disk; it does not protect
against a compromised application, which holds the keys.
"""
from __future__ import annotations

from collections.abc import Iterator

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.storage.base import FileStorage, StorageError

MAGIC = b"RAIENC1\n"


def parse_keys(raw: str) -> list[str]:
    return [k.strip() for k in raw.split(",") if k.strip()]


class EncryptedStorage:
    def __init__(self, inner: FileStorage, keys: list[str]):
        if not keys:
            raise StorageError("STORAGE_ENCRYPTION_KEYS is empty")
        try:
            self._f = MultiFernet([Fernet(k.encode()) for k in keys])
        except (ValueError, TypeError) as exc:
            raise StorageError("STORAGE_ENCRYPTION_KEYS must be Fernet keys (32 url-safe base64 bytes)") from exc
        self.inner = inner
        self.name = f"{inner.name}+encrypted"

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        self.inner.put(key, MAGIC + self._f.encrypt(data), content_type)

    def get(self, key: str) -> bytes:
        raw = self.inner.get(key)
        if not raw.startswith(MAGIC):
            return raw  # legacy plaintext object
        try:
            return self._f.decrypt(raw[len(MAGIC):])
        except InvalidToken as exc:
            raise StorageError("Stored file could not be decrypted (wrong or rotated-out key)") from exc

    def stream(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        data = self.get(key)  # Fernet is not streamable; uploads are capped at MAX_UPLOAD_MB

        def gen() -> Iterator[bytes]:
            for i in range(0, len(data), chunk_size):
                yield data[i:i + chunk_size]

        return gen()

    def exists(self, key: str) -> bool:
        return self.inner.exists(key)

    def delete(self, key: str) -> None:
        self.inner.delete(key)

    def check(self) -> None:
        self.inner.check()
