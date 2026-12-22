from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import decode_claims
from app.db.session import get_db
from app.models import User
from app.repositories.user import UserRepository

_bearer = HTTPBearer(auto_error=False, description="JWT access token")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if creds is None:
        raise UnauthorizedError("Not authenticated")
    user_id, version = decode_claims(creds.credentials, "access")
    user = UserRepository(db).get(user_id)
    if user is None:
        raise UnauthorizedError("User no longer exists")
    if version != user.token_version:
        raise UnauthorizedError("Your session has ended. Sign in again.")
    if user.is_demo:
        from app.services.demo import is_expired

        if is_expired(user):
            raise UnauthorizedError("Your demo session has expired. Start a new one with 'Explore Live Demo'.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_admin(user: CurrentUser) -> User:
    if not user.is_admin:
        raise ForbiddenError("Administrator access required")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
