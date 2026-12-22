import hashlib
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.errors import ConflictError, RateLimitError, UnauthorizedError, ValidationAppError
from app.core.rate_limit import limiter
from app.core.security import (
    create_token,
    decode_claims,
    hash_password,
    verify_password,
)
from app.models import User
from app.notifications import service as mail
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


def _login_key(email: str) -> str:
    return "loginfail:" + hashlib.sha256(email.lower().encode()).hexdigest()[:32]


def _tokens(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(user.id, "access", user.token_version),
        refresh_token=create_token(user.id, "refresh", user.token_version),
    )


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.users = UserRepository(db)

    def register(self, data: RegisterRequest) -> tuple[User, TokenResponse]:
        email = data.email.lower()
        if self.users.get_by_email(email):
            raise ConflictError("An account with this email already exists")
        user = self.users.add(
            User(name=data.name, email=email, hashed_password=hash_password(data.password))
        )
        logger.info("user_registered user_id=%s", user.id)
        mail.notify_user(user.id, "verify_email")
        audit.record("register", user_id=user.id)
        return user, _tokens(user)

    def login(self, data: LoginRequest) -> tuple[User, TokenResponse]:
        cfg = get_settings()
        key = _login_key(data.email)
        window = cfg.login_lockout_minutes * 60
        if limiter.blocked(key, cfg.login_max_failures, window):
            audit.record("login_blocked", detail={"reason": "too_many_failures"}, outcome="denied")
            raise RateLimitError("Too many failed sign-in attempts. Try again later or reset your password.")
        user = self.users.get_by_email(data.email.lower())
        hashed = user.hashed_password if user else _DUMMY_HASH
        ok = verify_password(data.password, hashed)
        if not user or not ok:
            limiter.hit(key)
            audit.record("login", user_id=user.id if user else None, outcome="denied")
            raise UnauthorizedError("Incorrect email or password")
        limiter.clear(key)
        logger.info("user_login user_id=%s", user.id)
        audit.record("login", user_id=user.id)
        return user, _tokens(user)

    def refresh(self, refresh_token: str) -> TokenResponse:
        user_id, version = decode_claims(refresh_token, "refresh")
        user = self.users.get(user_id)
        if not user:
            raise UnauthorizedError("User no longer exists")
        if version != user.token_version:
            raise UnauthorizedError("Your session has ended. Sign in again.")
        return _tokens(user)

    def logout_all(self, user: User) -> None:
        """Invalidate every access and refresh token issued so far (all devices)."""
        user.token_version += 1
        self.users.save(user)
        audit.record("logout_all", user_id=user.id)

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
            audit.record("password_change", user_id=user.id, outcome="denied")
            raise ValidationAppError("Current password is incorrect")
        user.hashed_password = hash_password(data.new_password)
        user.token_version += 1  # every existing session, including this one, must sign in again
        self.users.save(user)
        logger.info("password_changed user_id=%s", user.id)
        audit.record("password_changed", user_id=user.id)
        mail.notify_user(user.id, "password_changed")

    # ---------------------------------------------------------------- email verification / password reset
    def request_verification(self, user: User) -> bool:
        """Send a verification email. Returns False if the address is already verified."""
        if user.email_verified_at is not None:
            return False
        mail.notify_user(user.id, "verify_email")
        return True

    def verify_email(self, token: str) -> None:
        user_id = mail.consume_token(self.db, token, "verify_email")
        user = self.users.get(user_id)
        if user is None:
            raise ValidationAppError("This link is invalid or has expired. Request a new one.")
        user.email_verified_at = datetime.now(timezone.utc)
        self.users.save(user)
        logger.info("email_verified user_id=%s", user.id)
        audit.record("email_verified", user_id=user.id)

    def forgot_password(self, email: str) -> None:
        """Always returns normally: the caller must not reveal whether the address has an account."""
        user = self.users.get_by_email(email.lower())
        if user:
            mail.notify_user(user.id, "reset_password")
            audit.record("password_reset_requested", user_id=user.id)

    def reset_password(self, token: str, new_password: str) -> None:
        user_id = mail.consume_token(self.db, token, "reset_password")
        user = self.users.get(user_id)
        if user is None:
            raise ValidationAppError("This link is invalid or has expired. Request a new one.")
        user.hashed_password = hash_password(new_password)
        user.token_version += 1  # a reset is the answer to a suspected takeover: end all sessions
        mail.revoke_tokens(self.db, user.id, "reset_password")
        self.users.save(user)
        logger.info("password_reset user_id=%s", user.id)
        audit.record("password_reset", user_id=user.id)
        limiter.clear(_login_key(user.email))
        mail.notify_user(user.id, "password_changed")

    def delete_account_with_files(self, user: User, password: str, evidence_service) -> None:
        """Delete the account; uploaded files are removed from storage first, DB rows cascade."""
        if not verify_password(password, user.hashed_password):
            audit.record("account_delete", user_id=user.id, outcome="denied")
            raise ValidationAppError("Password is incorrect")
        user_id = user.id
        evidence_service.purge_user_files(user_id)
        self.users.delete(user)
        logger.info("account_deleted user_id=%s", user_id)
        audit.record("account_deleted", user_id=user_id)
