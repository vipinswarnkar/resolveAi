import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import UnauthorizedError

TokenType = Literal["access", "refresh", "mfa"]
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    data = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(data, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:_BCRYPT_MAX_BYTES], hashed.encode("utf-8"))
    except ValueError:
        return False


def create_token(user_id: uuid.UUID, token_type: TokenType, version: int = 0, jti: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    delta = {
        "access": timedelta(minutes=s.access_token_expire_minutes),
        "refresh": timedelta(days=s.refresh_token_expire_days),
        "mfa": timedelta(minutes=5),  # the window between a correct password and the second factor
    }[token_type]
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + delta).timestamp()),
        "jti": jti or uuid.uuid4().hex,
        "ver": version,  # compared with users.token_version: bumping it signs the user out everywhere
    }
    return jwt.encode(payload, s.jwt_secret_key, algorithm=s.jwt_algorithm)


def decode_claims(token: str, expected_type: TokenType) -> tuple[uuid.UUID, int]:
    s = get_settings()
    try:
        payload = jwt.decode(
            token, s.jwt_secret_key, algorithms=[s.jwt_algorithm], options={"require": ["exp", "iat", "sub", "type"]}
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token has expired") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid token") from exc
    if payload.get("type") != expected_type:
        raise UnauthorizedError("Wrong token type")
    try:
        return uuid.UUID(payload["sub"]), int(payload.get("ver", 0))
    except (KeyError, ValueError, TypeError) as exc:
        raise UnauthorizedError("Invalid token subject") from exc


def decode_refresh(token: str) -> tuple[uuid.UUID, int, str]:
    """(user id, token version, jti) of a valid refresh JWT. The jti is the key of its refresh_tokens row."""
    user_id, version = decode_claims(token, "refresh")
    # decode_claims has verified the signature; read the jti from the same payload
    jti = jwt.decode(token, options={"verify_signature": False}).get("jti")
    if not isinstance(jti, str) or not (16 <= len(jti) <= 32):
        raise UnauthorizedError("Invalid token")
    return user_id, version, jti


def decode_token(token: str, expected_type: TokenType) -> uuid.UUID:
    return decode_claims(token, expected_type)[0]
