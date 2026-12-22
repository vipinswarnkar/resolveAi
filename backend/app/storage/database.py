"""File storage in the application database.

For hosts without a persistent disk (Render's free web service wipes it on every restart and spin-down). Bytes live in the
``stored_files`` table, so they survive restarts and are deleted by the same cleanup job that deletes demo accounts.
It is meant for a small public demo, not production: every file counts against the database quota, so new files are
refused once the stored total passes ``DATABASE_STORAGE_MAX_MB``. Use S3-compatible storage for anything larger.
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db import session as db_session
from app.models.stored_file import StoredFile
from app.storage.base import StorageError, StorageNotFound, validate_key


class DatabaseStorage:
    name = "database"

    def __init__(self, max_total_bytes: int | None = None):
        self.max_total_bytes = (get_settings().database_storage_max_mb * 1024 * 1024
                                if max_total_bytes is None else max_total_bytes)

    @staticmethod
    def _session():
        return db_session.SessionLocal()

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        validate_key(key)
        db = self._session()
        try:
            existing = db.get(StoredFile, key)
            used = db.scalar(select(func.coalesce(func.sum(StoredFile.size), 0))) or 0
            if self.max_total_bytes and used - (existing.size if existing else 0) + len(data) > self.max_total_bytes:
                raise StorageError("The demo's file storage is full. Reset your demo data or try again later.")
            if existing is None:
                db.add(StoredFile(key=key, data=data, content_type=content_type, size=len(data)))
            else:
                existing.data, existing.content_type, existing.size = data, content_type, len(data)
            db.commit()
        except StorageError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise StorageError(f"Could not write file ({type(exc).__name__})") from exc
        finally:
            db.close()

    def get(self, key: str) -> bytes:
        validate_key(key)
        db = self._session()
        try:
            row = db.get(StoredFile, key)
            if row is None:
                raise StorageNotFound("File not found")
            return bytes(row.data)
        except SQLAlchemyError as exc:
            raise StorageError(f"Could not read file ({type(exc).__name__})") from exc
        finally:
            db.close()

    def stream(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        data = self.get(key)  # files are small (the demo caps uploads at 1 MB); this also raises StorageNotFound before streaming starts

        def gen() -> Iterator[bytes]:
            for i in range(0, len(data), chunk_size):
                yield data[i:i + chunk_size]

        return gen()

    def exists(self, key: str) -> bool:
        validate_key(key)
        db = self._session()
        try:
            return db.scalar(select(func.count()).select_from(StoredFile).where(StoredFile.key == key)) == 1
        except SQLAlchemyError as exc:
            raise StorageError(f"Could not check file ({type(exc).__name__})") from exc
        finally:
            db.close()

    def delete(self, key: str) -> None:
        validate_key(key)
        db = self._session()
        try:
            db.execute(delete(StoredFile).where(StoredFile.key == key))
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            raise StorageError(f"Could not delete file ({type(exc).__name__})") from exc
        finally:
            db.close()

    def check(self) -> None:
        db = self._session()
        try:
            db.execute(text("SELECT 1 FROM stored_files LIMIT 1"))
        except SQLAlchemyError as exc:
            raise StorageError(f"Database file storage unavailable ({type(exc).__name__})") from exc
        finally:
            db.close()
