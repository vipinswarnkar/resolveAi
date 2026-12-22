"""S3 (and S3-compatible: MinIO, Cloudflare R2, Backblaze B2) storage using the official boto3 SDK.

Credentials come from ``S3_ACCESS_KEY_ID`` / ``S3_SECRET_ACCESS_KEY`` when set, otherwise from boto3's standard
chain (instance role, workload identity, ``AWS_*`` variables). Objects are encrypted server-side (SSE-S3 by default,
or SSE-KMS with ``S3_KMS_KEY_ID``). boto3 handles request signing and retries (standard mode); timeouts are explicit.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from app.storage.base import StorageError, StorageNotFound, validate_key

logger = logging.getLogger("app.storage")

_NOT_FOUND = {"404", "NoSuchKey", "NotFound"}


class S3Storage:
    name = "s3"

    def __init__(
        self, bucket: str, *, prefix: str = "", region: str | None = None, endpoint_url: str | None = None,
        access_key_id: str | None = None, secret_access_key: str | None = None, sse: str = "AES256",
        kms_key_id: str | None = None, connect_timeout_s: float = 5.0, read_timeout_s: float = 30.0,
        max_attempts: int = 4, addressing_style: str = "auto", client: Any = None,
    ):
        if not bucket:
            raise StorageError("S3_BUCKET is required for the S3 storage backend")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.sse = sse
        self.kms_key_id = kms_key_id
        if client is None:
            import boto3
            from botocore.config import Config

            kwargs: dict[str, Any] = {}
            if access_key_id and secret_access_key:
                kwargs.update(aws_access_key_id=access_key_id, aws_secret_access_key=secret_access_key)
            client = boto3.client(
                "s3", region_name=region, endpoint_url=endpoint_url or None,
                config=Config(connect_timeout=connect_timeout_s, read_timeout=read_timeout_s,
                              retries={"max_attempts": max_attempts, "mode": "standard"},
                              s3={"addressing_style": addressing_style}, user_agent_extra="resolveai"),
                **kwargs,
            )
        self.client = client

    # ------------------------------------------------------------------ helpers
    def _k(self, key: str) -> str:
        validate_key(key)
        return f"{self.prefix}/{key}" if self.prefix else key

    @staticmethod
    def _code(exc: Exception) -> str:
        return str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))

    def _wrap(self, op: str, exc: Exception) -> StorageError:
        code = self._code(exc)
        if code in _NOT_FOUND:
            return StorageNotFound("File not found")
        # the exception text can name the bucket; log the code only, never the request (no credentials in messages)
        logger.warning("storage_s3_error op=%s code=%s type=%s", op, code or "-", type(exc).__name__)
        return StorageError(f"Storage {op} failed ({code or type(exc).__name__})")

    # ---------------------------------------------------------------------- API
    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        args: dict[str, Any] = {"Bucket": self.bucket, "Key": self._k(key), "Body": data}
        if content_type:
            args["ContentType"] = content_type
        if self.sse == "aws:kms":
            args["ServerSideEncryption"] = "aws:kms"
            if self.kms_key_id:
                args["SSEKMSKeyId"] = self.kms_key_id
        elif self.sse:
            args["ServerSideEncryption"] = self.sse
        try:
            self.client.put_object(**args)
        except Exception as exc:  # noqa: BLE001  (botocore raises many types; all become StorageError)
            raise self._wrap("put", exc) from exc

    def _body(self, key: str):
        try:
            return self.client.get_object(Bucket=self.bucket, Key=self._k(key))["Body"]
        except Exception as exc:  # noqa: BLE001
            raise self._wrap("get", exc) from exc

    def get(self, key: str) -> bytes:
        body = self._body(key)
        try:
            return body.read()
        except Exception as exc:  # noqa: BLE001
            raise self._wrap("get", exc) from exc
        finally:
            body.close()

    def stream(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        body = self._body(key)  # raises StorageNotFound now, not midway through a response

        def gen() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(chunk_size)
            except Exception as exc:  # noqa: BLE001
                raise self._wrap("get", exc) from exc
            finally:
                body.close()

        return gen()

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._k(key))
            return True
        except Exception as exc:  # noqa: BLE001
            if self._code(exc) in _NOT_FOUND:
                return False
            raise self._wrap("head", exc) from exc

    def delete(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=self._k(key))  # S3 delete is already idempotent
        except Exception as exc:  # noqa: BLE001
            raise self._wrap("delete", exc) from exc

    def check(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception as exc:  # noqa: BLE001
            raise self._wrap("check", exc) from exc
