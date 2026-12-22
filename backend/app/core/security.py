import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import UnauthorizedError

TokenType = Literal["access", "refresh"]
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    data = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(data, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:_BCRYPT_MAX_BYTES], hashed.encode("utf-8"))
    except ValueError:
        return False


def create_token(user_id: uuid.UUID, token_type: TokenType, version: int = 0) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    delta = (
        timedelta(minutes=s.access_token_expire_minutes)
        if token_type == "access"
        else timedelta(days=s.refresh_token_expire_days)
    )
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + delta).timestamp()),
        "jti": uuid.uuid4().hex,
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


def decode_token(token: str, expected_type: TokenType) -> uuid.UUID:
    return decode_claims(token, expected_type)[0]
