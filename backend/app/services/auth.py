import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.errors import ConflictError, ForbiddenError, RateLimitError, UnauthorizedError, ValidationAppError
from app.core.rate_limit import limiter
from app.core.security import (
    create_token,
    decode_claims,
    decode_refresh,
    hash_password,
    verify_password,
)
from app.models import RefreshToken, User
from app.notifications import service as mail
from app.repositories.user import UserRepository
from app.services.mfa import MfaService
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


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ sessions (refresh-token rotation)
    def issue_tokens(self, user: User, family_id: str | None = None) -> TokenResponse:
        """A new access token and a new single-use refresh token. A login starts a family; a refresh continues it."""
        s = get_settings()
        jti = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        self.db.add(RefreshToken(
            jti=jti, user_id=user.id, family_id=family_id or uuid.uuid4().hex, created_at=now,
            expires_at=now + timedelta(days=s.refresh_token_expire_days)))
        self.db.commit()
        return TokenResponse(
            access_token=create_token(user.id, "access", user.token_version),
            refresh_token=create_token(user.id, "refresh", user.token_version, jti=jti),
        )

    def _revoke_family(self, family_id: str) -> None:
        self.db.execute(update(RefreshToken).where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
                        .values(revoked_at=datetime.now(timezone.utc)))
        self.db.commit()

    def revoke_all_sessions(self, user_id: uuid.UUID) -> None:
        self.db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                        .values(revoked_at=datetime.now(timezone.utc)))
        self.db.commit()

    def end_session(self, refresh_token: str | None) -> None:
        """Sign-out of this device: revoke the token's family. A bad or expired token is ignored (idempotent)."""
        if not refresh_token:
            return
        try:
            _, _, jti = decode_refresh(refresh_token)
        except UnauthorizedError:
            return
        row = self.db.get(RefreshToken, jti)
        if row is not None:
            self._revoke_family(row.family_id)

    def register(self, data: RegisterRequest) -> tuple[User, TokenResponse]:
        cfg = get_settings()
        if cfg.demo_mode and not cfg.demo_allow_registration:
            # the public demo collects no real consumer data: visitors use a guest session instead
            audit.record("register", outcome="denied", detail={"reason": "demo_registration_closed"})
            raise ForbiddenError("Sign-up is closed on the public demo. Use 'Explore Live Demo' to try the app as a guest.")
        email = data.email.lower()
        if self.users.get_by_email(email):
            raise ConflictError("An account with this email already exists")
        user = self.users.add(
            User(name=data.name, email=email, hashed_password=hash_password(data.password))
        )
        logger.info("user_registered user_id=%s", user.id)
        mail.notify_user(user.id, "verify_email")
        audit.record("register", user_id=user.id)
        return user, self.issue_tokens(user)

    def login(self, data: LoginRequest) -> tuple[User, TokenResponse | None, str | None]:
        """(user, tokens, None) for a finished sign-in; (user, None, mfa_token) when a second factor is still needed."""
        cfg = get_settings()
        key = _login_key(data.email)
        window = cfg.login_lockout_minutes * 60
        if limiter.blocked(key, cfg.login_max_failures, window):
            audit.record("login_blocked", detail={"reason": "too_many_failures"}, outcome="denied")
            raise RateLimitError("Too many failed sign-in attempts. Try again later or reset your password.")
        user = self.users.get_by_email(data.email.lower())
        hashed = user.hashed_password if user else _DUMMY_HASH
        ok = verify_password(data.password, hashed)
        if not user or not ok or user.is_demo:   # guests have no usable password: they only ever hold a session token
            limiter.hit(key, window)
            audit.record("login", user_id=user.id if user else None, outcome="denied")
            raise UnauthorizedError("Incorrect email or password")
        limiter.clear(key)
        if user.mfa_enabled:
            audit.record("login_mfa_required", user_id=user.id)
            return user, None, create_token(user.id, "mfa", user.token_version)
        logger.info("user_login user_id=%s", user.id)
        audit.record("login", user_id=user.id)
        return user, self.issue_tokens(user), None

    def complete_mfa_login(self, mfa_token: str, code: str) -> tuple[User, TokenResponse]:
        user_id, version = decode_claims(mfa_token, "mfa")
        user = self.users.get(user_id)
        if not user or version != user.token_version or not user.mfa_enabled:
            raise UnauthorizedError("Your sign-in expired. Start again.")
        MfaService(self.db).verify_second_factor(user, code)
        logger.info("user_login user_id=%s mfa=1", user.id)
        audit.record("login", user_id=user.id, detail={"mfa": True})
        return user, self.issue_tokens(user)

    def refresh(self, refresh_token: str) -> TokenResponse:
        """Rotate: the presented token is spent and a new pair is issued in the same family.

        Presenting a token that was already spent (beyond a short race window) means two parties hold the same
        chain, which is what a stolen refresh token looks like. The whole family is revoked and every session of
        the user ends (token_version bump), because an access token already in the thief's hands cannot be recalled
        any other way.
        """
        user_id, version, jti = decode_refresh(refresh_token)
        ended = UnauthorizedError("Your session has ended. Sign in again.")
        row = self.db.scalar(select(RefreshToken).where(RefreshToken.jti == jti).with_for_update())
        if row is None or row.user_id != user_id:
            raise UnauthorizedError("Invalid token")
        user = self.users.get(user_id)
        if not user:
            raise UnauthorizedError("User no longer exists")
        if version != user.token_version or row.revoked_at is not None:
            raise ended
        if user.is_demo:
            from app.services.demo import is_expired

            if is_expired(user):
                raise UnauthorizedError("Your demo session has expired. Start a new one with 'Explore Live Demo'.")
        now = datetime.now(timezone.utc)
        if row.used_at is not None:
            used = row.used_at if row.used_at.tzinfo else row.used_at.replace(tzinfo=timezone.utc)
            if (now - used).total_seconds() > get_settings().refresh_reuse_leeway_seconds:
                self._revoke_family(row.family_id)
                user.token_version += 1
                self.users.save(user)
                audit.record("refresh_reuse_detected", user_id=user.id, outcome="denied")
                logger.warning("refresh_token_reuse user_id=%s", user.id)
                raise ended
        else:
            row.used_at = now
        self.db.commit()
        return self.issue_tokens(user, family_id=row.family_id)

    def logout_all(self, user: User) -> None:
        """Invalidate every access and refresh token issued so far (all devices)."""
        user.token_version += 1
        self.users.save(user)
        self.revoke_all_sessions(user.id)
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
        self.revoke_all_sessions(user.id)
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
        self.revoke_all_sessions(user.id)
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
