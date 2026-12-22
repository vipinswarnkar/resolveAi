"""TOTP (RFC 6238) second factor with single-use recovery codes.

* Setup stores an encrypted seed but does NOT turn MFA on: only a correct first code (proof the authenticator works)
  does, so a user can never lock themselves out by abandoning setup.
* A code is accepted once: ``mfa_last_step`` rejects replay of the same 30-second code.
* Recovery codes are random, shown once, stored hashed, and single-use.
* Failed attempts count against the same lockout as password failures (per user).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import pyotp
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import audit, secrets_box
from app.core.config import get_settings
from app.core.errors import ConflictError, RateLimitError, UnauthorizedError, ValidationAppError
from app.core.rate_limit import limiter
from app.core.security import verify_password
from app.models import MfaRecoveryCode, User

logger = logging.getLogger("resolveai.mfa")
STEP = 30
RECOVERY_COUNT = 10
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes (i, l, o, 0, 1)


@dataclass
class Setup:
    secret: str
    otpauth_uri: str
    issuer: str


def _fail_key(user: User) -> str:
    return f"mfafail:{user.id}"


def _hash_code(code: str) -> str:
    return hashlib.sha256(re.sub(r"[^a-z0-9]", "", code.lower()).encode()).hexdigest()


def _new_recovery_code() -> str:
    a = "".join(secrets.choice(_ALPHABET) for _ in range(5))
    b = "".join(secrets.choice(_ALPHABET) for _ in range(5))
    return f"{a}-{b}"  # ~50 bits: infeasible to guess within the lockout limits


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The 30-second step whose code equals ``code`` (current step +/- 1 for clock drift), else None."""
    code = re.sub(r"\s", "", code)
    if not re.fullmatch(r"\d{6}", code):
        return None
    totp = pyotp.TOTP(secret, interval=STEP)
    current = int((now if now is not None else time.time()) // STEP)
    found = None
    for step in (current - 1, current, current + 1):  # no early exit: constant work whichever matches
        if hmac.compare_digest(totp.generate_otp(step), code):
            found = step
    return found


class MfaService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------ enrolment
    def begin_setup(self, user: User, password: str) -> Setup:
        if not verify_password(password, user.hashed_password):
            audit.record("mfa_setup", user_id=user.id, outcome="denied")
            raise ValidationAppError("Password is incorrect")
        if user.mfa_enabled:
            raise ConflictError("Two-step verification is already on. Turn it off first to set it up again.")
        secret = pyotp.random_base32()
        user.mfa_secret_enc = secrets_box.encrypt(secret)
        self.db.commit()
        issuer = get_settings().mfa_issuer
        uri = pyotp.TOTP(secret, interval=STEP).provisioning_uri(name=user.email, issuer_name=issuer)
        audit.record("mfa_setup_started", user_id=user.id)
        return Setup(secret=secret, otpauth_uri=uri, issuer=issuer)

    def enable(self, user: User, code: str) -> list[str]:
        if user.mfa_enabled:
            raise ConflictError("Two-step verification is already on.")
        if not user.mfa_secret_enc:
            raise ValidationAppError("Start setup first.")
        step = self._check_totp(user, code, count_failure=True)
        if step is None:
            audit.record("mfa_enable", user_id=user.id, outcome="denied")
            raise ValidationAppError("That code is not correct. Check your authenticator app and try again.")
        user.mfa_enabled_at = datetime.now(timezone.utc)
        user.mfa_last_step = step
        codes = self._new_recovery_codes(user)
        self.db.commit()
        limiter.clear(_fail_key(user))
        audit.record("mfa_enabled", user_id=user.id)
        return codes

    def disable(self, user: User, password: str, code: str) -> None:
        if not user.mfa_enabled:
            raise ValidationAppError("Two-step verification is not on.")
        if not verify_password(password, user.hashed_password):
            audit.record("mfa_disable", user_id=user.id, outcome="denied")
            raise ValidationAppError("Password is incorrect")
        self.verify_second_factor(user, code)
        user.mfa_secret_enc = None
        user.mfa_enabled_at = None
        user.mfa_last_step = None
        self.db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
        self.db.commit()
        audit.record("mfa_disabled", user_id=user.id)

    def regenerate_recovery_codes(self, user: User, password: str, code: str) -> list[str]:
        if not user.mfa_enabled:
            raise ValidationAppError("Two-step verification is not on.")
        if not verify_password(password, user.hashed_password):
            audit.record("mfa_recovery_regenerate", user_id=user.id, outcome="denied")
            raise ValidationAppError("Password is incorrect")
        self.verify_second_factor(user, code)
        codes = self._new_recovery_codes(user)
        self.db.commit()
        audit.record("mfa_recovery_regenerated", user_id=user.id)
        return codes

    def recovery_codes_left(self, user: User) -> int:
        return len(self.db.scalars(select(MfaRecoveryCode.id).where(
            MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None))).all())

    # --------------------------------------------------------------- verification
    def verify_second_factor(self, user: User, code: str) -> str:
        """Accept a TOTP code or an unused recovery code. Returns 'totp' or 'recovery'. Raises on failure/lockout."""
        cfg = get_settings()
        key = _fail_key(user)
        if limiter.blocked(key, cfg.login_max_failures, cfg.login_lockout_minutes * 60):
            audit.record("mfa_blocked", user_id=user.id, outcome="denied")
            raise RateLimitError("Too many incorrect codes. Try again later.")
        code = (code or "").strip()
        step = self._check_totp(user, code, count_failure=False)
        if step is not None:
            user.mfa_last_step = step
            self.db.commit()
            limiter.clear(key)
            return "totp"
        if self._use_recovery_code(user, code):
            limiter.clear(key)
            audit.record("mfa_recovery_code_used", user_id=user.id)
            return "recovery"
        limiter.hit(key, cfg.login_lockout_minutes * 60)
        audit.record("mfa_verify", user_id=user.id, outcome="denied")
        raise UnauthorizedError("That code is not correct.")

    def _check_totp(self, user: User, code: str, *, count_failure: bool) -> int | None:
        secret = secrets_box.decrypt(user.mfa_secret_enc) if user.mfa_secret_enc else None
        if secret is None:
            return None
        step = matching_step(secret, code)
        if step is None or (user.mfa_last_step is not None and step <= user.mfa_last_step):
            if count_failure:
                limiter.hit(_fail_key(user), get_settings().login_lockout_minutes * 60)
            return None  # wrong, or a replay of a code that was already used
        return step

    def _use_recovery_code(self, user: User, code: str) -> bool:
        if not re.fullmatch(r"[A-Za-z0-9]{5}[- ]?[A-Za-z0-9]{5}", code):
            return False
        row = self.db.scalar(select(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.code_hash == _hash_code(code),
            MfaRecoveryCode.used_at.is_(None)).with_for_update())
        if row is None:
            return False
        row.used_at = datetime.now(timezone.utc)
        self.db.commit()
        return True

    def _new_recovery_codes(self, user: User) -> list[str]:
        self.db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
        codes = [_new_recovery_code() for _ in range(RECOVERY_COUNT)]
        for c in codes:
            self.db.add(MfaRecoveryCode(user_id=user.id, code_hash=_hash_code(c)))
        return codes
