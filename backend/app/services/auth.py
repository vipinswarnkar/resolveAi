import logging

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnauthorizedError, ValidationAppError
from app.core.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import User
from app.repositories.user import UserRepository
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UpdateProfileRequest,
)

logger = logging.getLogger("resolveai.auth")

# Constant-time-ish defence against user enumeration on login.
_DUMMY_HASH = hash_password("not-a-real-password-1")


def _tokens(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(user.id, "access"),
        refresh_token=create_token(user.id, "refresh"),
    )


class AuthService:
    def __init__(self, db: Session):
        self.users = UserRepository(db)

    def register(self, data: RegisterRequest) -> tuple[User, TokenResponse]:
        email = data.email.lower()
        if self.users.get_by_email(email):
            raise ConflictError("An account with this email already exists")
        user = self.users.add(
            User(name=data.name, email=email, hashed_password=hash_password(data.password))
        )
        logger.info("user_registered user_id=%s", user.id)
        return user, _tokens(user)

    def login(self, data: LoginRequest) -> tuple[User, TokenResponse]:
        user = self.users.get_by_email(data.email.lower())
        hashed = user.hashed_password if user else _DUMMY_HASH
        ok = verify_password(data.password, hashed)
        if not user or not ok:
            raise UnauthorizedError("Incorrect email or password")
        logger.info("user_login user_id=%s", user.id)
        return user, _tokens(user)

    def refresh(self, refresh_token: str) -> TokenResponse:
        user_id = decode_token(refresh_token, "refresh")
        user = self.users.get(user_id)
        if not user:
            raise UnauthorizedError("User no longer exists")
        return _tokens(user)

    def update_profile(self, user: User, data: UpdateProfileRequest) -> User:
        if data.name is not None:
            user.name = data.name.strip()
        if data.phone is not None:
            user.phone = data.phone.strip() or None
        if data.notification_prefs is not None:
            user.notification_prefs = data.notification_prefs.model_dump()
        return self.users.save(user)

    def change_password(self, user: User, data: ChangePasswordRequest) -> None:
        if not verify_password(data.current_password, user.hashed_password):
            raise ValidationAppError("Current password is incorrect")
        user.hashed_password = hash_password(data.new_password)
        self.users.save(user)
        logger.info("password_changed user_id=%s", user.id)

    def delete_account_with_files(self, user: User, password: str, evidence_service) -> None:
        """Delete the account; uploaded files are removed from storage first, DB rows cascade."""
        if not verify_password(password, user.hashed_password):
            raise ValidationAppError("Password is incorrect")
        user_id = user.id
        evidence_service.purge_user_files(user_id)
        self.users.delete(user)
        logger.info("account_deleted user_id=%s", user_id)
