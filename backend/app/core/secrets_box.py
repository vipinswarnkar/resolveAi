"""Encrypt small secrets stored in the database (TOTP seeds). Fernet (AES + HMAC) from the ``cryptography`` package.

Key: ``MFA_ENCRYPTION_KEY`` (a Fernet key) when set; otherwise derived with HKDF-SHA256 from ``JWT_SECRET_KEY``.
The derived key is convenient but ties MFA to the JWT secret: rotating ``JWT_SECRET_KEY`` would make every stored
TOTP seed undecryptable. Set ``MFA_ENCRYPTION_KEY`` explicitly in production. Several comma-separated keys are
accepted (first encrypts, all decrypt) so the key can be rotated.
"""
from __future__ import annotations

import base64

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings


def _fernet() -> MultiFernet:
    s = get_settings()
    keys = [k.strip() for k in s.mfa_encryption_key.split(",") if k.strip()]
    if not keys:
        raw = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"resolveai-mfa-v1").derive(s.jwt_secret_key.encode())
        keys = [base64.urlsafe_b64encode(raw).decode()]
    return MultiFernet([Fernet(k.encode()) for k in keys])


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str | None:
    """The plaintext, or None if it cannot be decrypted (wrong/rotated-out key). Never raises on bad data."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None
