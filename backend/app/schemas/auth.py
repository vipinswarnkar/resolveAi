import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _strong(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(password.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("Password must contain at least one letter and one digit")
    return password


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return _strong(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(BaseModel):
    """The body is optional: with AUTH_REFRESH_COOKIE=true the refresh token travels in an HttpOnly cookie instead."""

    refresh_token: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class NotificationPrefs(BaseModel):
    email_updates: bool = True
    follow_up_reminders: bool = True


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: EmailStr
    email_verified: bool = False
    is_admin: bool = False
    is_demo: bool = False
    demo_expires_at: datetime | None = None
    mfa_enabled: bool = False
    phone: str | None = None
    notification_prefs: NotificationPrefs
    created_at: datetime


class AuthResponse(BaseModel):
    user: UserOut
    tokens: TokenResponse


class LoginResponse(BaseModel):
    """Either a finished sign-in (``user`` + ``tokens``) or, for accounts with two-step verification on,
    ``mfa_required`` plus a short-lived ``mfa_token`` to send to ``/auth/mfa/verify`` together with a code."""

    user: UserOut | None = None
    tokens: TokenResponse | None = None
    mfa_required: bool = False
    mfa_token: str | None = None


class MfaPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str
    issuer: str


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=20)


class MfaDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=20)


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class MfaStatusOut(BaseModel):
    enabled: bool
    recovery_codes_left: int


class UpdateProfileRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    notification_prefs: NotificationPrefs | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return _strong(v)


class DeleteAccountRequest(BaseModel):
    password: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return _strong(v)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class MessageResponse(BaseModel):
    message: str


class SecurityEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event: str
    outcome: str
    created_at: datetime
    ip: str | None = None
