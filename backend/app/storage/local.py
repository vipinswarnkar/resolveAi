from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

from app.storage.base import StorageError, StorageNotFound, validate_key


class LocalStorage:
    name = "local"

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / validate_key(key)).resolve()
        if not p.is_relative_to(self.root):  # defence in depth: symlinks, odd normalisation
            raise StorageNotFound("File not found")
        return p

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        p = self._path(key)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            # write to a temp file in the same directory, then rename: readers never see a half-written file
            fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tmp-")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                os.replace(tmp, p)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise StorageError(f"Could not write file ({type(exc).__name__})") from exc

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise StorageNotFound("File not found") from exc
        except OSError as exc:
            raise StorageError(f"Could not read file ({type(exc).__name__})") from exc

    def stream(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        p = self._path(key)
        try:
            f = p.open("rb")
        except FileNotFoundError as exc:
            raise StorageNotFound("File not found") from exc
        except OSError as exc:
            raise StorageError(f"Could not read file ({type(exc).__name__})") from exc

        def gen() -> Iterator[bytes]:
            with f:
                while chunk := f.read(chunk_size):
                    yield chunk

        return gen()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(f"Could not delete file ({type(exc).__name__})") from exc

    def check(self) -> None:
        try:
            fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".health-")
            os.close(fd)
            os.unlink(tmp)
        except OSError as exc:
            raise StorageError(f"Storage directory is not writable ({type(exc).__name__})") from exc
