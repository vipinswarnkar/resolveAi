import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.api.paging import set_total
from app.core import audit
from app.core.config import get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.rate_limit import auth_rate_limit, limiter
from app.models import AuditEvent
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaPasswordRequest,
    MfaSetupOut,
    MfaStatusOut,
    MfaVerifyRequest,
    RecoveryCodesOut,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    SecurityEventOut,
    ResetPasswordRequest,
    TokenResponse,
    UpdateProfileRequest,
    UserOut,
    VerifyEmailRequest,
)
from app.services.auth import AuthService
from app.services.mfa import MfaService
from app.services.evidence import EvidenceService
from app.services.data_export import build_export

router = APIRouter(prefix="/auth", tags=["Authentication"])

REFRESH_COOKIE = "resolveai_refresh"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "resolveai"


def _with_cookie(response: Response, tokens: TokenResponse) -> TokenResponse:
    """With AUTH_REFRESH_COOKIE the refresh token goes into an HttpOnly cookie and is blanked in the JSON body."""
    s = get_settings()
    if not s.auth_refresh_cookie:
        return tokens
    response.set_cookie(
        REFRESH_COOKIE, tokens.refresh_token, max_age=s.refresh_token_expire_days * 86400, httponly=True,
        secure=s.cookie_is_secure, samesite="strict", path=f"{s.api_v1_prefix}/auth",
    )
    return tokens.model_copy(update={"refresh_token": ""})


def _clear_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(REFRESH_COOKIE, path=f"{s.api_v1_prefix}/auth", httponly=True,
                           secure=s.cookie_is_secure, samesite="strict")


def _require_csrf_guard(request: Request) -> None:
    """A cookie is sent by the browser automatically, so cookie-authenticated requests must prove they came from our
    own JavaScript: a custom header (which a cross-site form cannot set and a cross-origin fetch cannot send without
    passing the CORS allow-list) and, when the browser states one, an allowed Origin."""
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise ForbiddenError("Missing request header")
    origin = request.headers.get("origin")
    if origin and origin not in get_settings().cors_origin_list and origin != str(request.base_url).rstrip("/"):
        raise ForbiddenError("Origin not allowed")


def _not_guest(user) -> None:
    if user.is_demo:
        raise ForbiddenError("Not available in the demo. Guest data is deleted automatically; use 'Reset demo data'.")


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
    summary="Create an account",
)
def register(data: RegisterRequest, db: DbSession, response: Response) -> AuthResponse:
    user, tokens = AuthService(db).register(data)
    return AuthResponse(user=UserOut.model_validate(user), tokens=_with_cookie(response, tokens))


@router.post(
    "/login",
    response_model=LoginResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Log in with email and password (returns mfa_required when two-step verification is on)",
)
def login(data: LoginRequest, db: DbSession, response: Response) -> LoginResponse:
    user, tokens, mfa_token = AuthService(db).login(data)
    if tokens is None:
        return LoginResponse(mfa_required=True, mfa_token=mfa_token)
    return LoginResponse(user=UserOut.model_validate(user), tokens=_with_cookie(response, tokens))


@router.post(
    "/mfa/verify",
    response_model=AuthResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Finish sign-in with an authenticator code or a recovery code",
)
def mfa_verify(data: MfaVerifyRequest, db: DbSession, response: Response) -> AuthResponse:
    user, tokens = AuthService(db).complete_mfa_login(data.mfa_token, data.code)
    return AuthResponse(user=UserOut.model_validate(user), tokens=_with_cookie(response, tokens))


@router.get("/mfa", response_model=MfaStatusOut, summary="Is two-step verification on?")
def mfa_status(user: CurrentUser, db: DbSession) -> MfaStatusOut:
    return MfaStatusOut(enabled=user.mfa_enabled, recovery_codes_left=MfaService(db).recovery_codes_left(user) if user.mfa_enabled else 0)


@router.post("/mfa/setup", response_model=MfaSetupOut, dependencies=[Depends(auth_rate_limit)],
             summary="Start two-step verification: returns the authenticator secret (nothing is enforced yet)")
def mfa_setup(data: MfaPasswordRequest, user: CurrentUser, db: DbSession) -> MfaSetupOut:
    s = MfaService(db).begin_setup(user, data.password)
    return MfaSetupOut(secret=s.secret, otpauth_uri=s.otpauth_uri, issuer=s.issuer)


@router.post("/mfa/enable", response_model=RecoveryCodesOut, dependencies=[Depends(auth_rate_limit)],
             summary="Confirm the first code to turn two-step verification on; returns recovery codes once")
def mfa_enable(data: MfaCodeRequest, user: CurrentUser, db: DbSession) -> RecoveryCodesOut:
    return RecoveryCodesOut(recovery_codes=MfaService(db).enable(user, data.code))


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(auth_rate_limit)],
             summary="Turn two-step verification off (password and a current code required)")
def mfa_disable(data: MfaDisableRequest, user: CurrentUser, db: DbSession) -> Response:
    MfaService(db).disable(user, data.password, data.code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesOut, dependencies=[Depends(auth_rate_limit)],
             summary="Replace the recovery codes (password and a current code required)")
def mfa_recovery_codes(data: MfaDisableRequest, user: CurrentUser, db: DbSession) -> RecoveryCodesOut:
    return RecoveryCodesOut(recovery_codes=MfaService(db).regenerate_recovery_codes(user, data.password, data.code))


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Exchange a refresh token for a new token pair",
)
def refresh(request: Request, response: Response, db: DbSession, data: RefreshRequest | None = None) -> TokenResponse:
    token = data.refresh_token if data else None
    if not token and get_settings().auth_refresh_cookie:
        token = request.cookies.get(REFRESH_COOKIE)
        if token:
            _require_csrf_guard(request)
    if not token:
        raise UnauthorizedError("No refresh token")
    return _with_cookie(response, AuthService(db).refresh(token))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT,
             summary="Sign out this device: revokes its refresh-token family and clears the cookie")
def logout(request: Request, db: DbSession, data: RefreshRequest | None = None) -> Response:
    token = data.refresh_token if data else None
    if not token and request.cookies.get(REFRESH_COOKIE):
        try:
            _require_csrf_guard(request)  # a cross-site page must not be able to trigger a revoke with the cookie
            token = request.cookies.get(REFRESH_COOKIE)
        except ForbiddenError:
            token = None  # still clear the cookie below; that is harmless
    AuthService(db).end_session(token)  # revokes this device's token family so a copied refresh token is dead too
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_cookie(out)
    return out


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT,
             summary="Sign out of every device: invalidates all issued tokens")
def logout_all(user: CurrentUser, db: DbSession) -> Response:
    AuthService(db).logout_all(user)
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_cookie(out)
    return out


@router.get("/me", response_model=UserOut, summary="Current user")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut, summary="Update profile / notification preferences")
def update_me(data: UpdateProfileRequest, user: CurrentUser, db: DbSession) -> UserOut:
    return UserOut.model_validate(AuthService(db).update_profile(user, data))


@router.post(
    "/change-password", status_code=status.HTTP_204_NO_CONTENT, summary="Change password"
)
def change_password(data: ChangePasswordRequest, user: CurrentUser, db: DbSession) -> Response:
    _not_guest(user)
    AuthService(db).change_password(user, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, summary="Delete my account and data")
def delete_me(data: DeleteAccountRequest, user: CurrentUser, db: DbSession) -> Response:
    _not_guest(user)
    AuthService(db).delete_account_with_files(user, data.password, EvidenceService(db))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth_rate_limit)],
    summary="Email a password-reset link",
)
def forgot_password(data: ForgotPasswordRequest, db: DbSession) -> MessageResponse:
    AuthService(db).forgot_password(data.email)
    # Same answer whether or not the address has an account.
    return MessageResponse(message="If that address has an account, a reset link has been sent.")


@router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
    summary="Set a new password using an emailed token",
)
def reset_password(data: ResetPasswordRequest, db: DbSession) -> Response:
    AuthService(db).reset_password(data.token, data.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/verify-email/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth_rate_limit)],
    summary="Email me a verification link",
)
def request_verification(user: CurrentUser, db: DbSession) -> MessageResponse:
    sent = AuthService(db).request_verification(user)
    return MessageResponse(message="Verification email sent." if sent else "Your email address is already verified.")


@router.post(
    "/verify-email",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
    summary="Confirm an email address using an emailed token",
)
def verify_email(data: VerifyEmailRequest, db: DbSession) -> Response:
    AuthService(db).verify_email(data.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/export", summary="Download everything held about me as JSON")
def export_me(user: CurrentUser, db: DbSession) -> Response:
    limiter.check(f"export:{user.id}", get_settings().export_rate_per_hour, 3600)
    body = json.dumps(build_export(db, user), indent=2, ensure_ascii=False)
    audit.record("data_exported", user_id=user.id)
    return Response(
        body, media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="resolveai-export.json"', "Cache-Control": "no-store"},
    )


@router.get("/me/activity", response_model=list[SecurityEventOut], summary="My recent security events")
def my_activity(user: CurrentUser, db: DbSession, response: Response,
                limit: Annotated[int, Query(ge=1, le=200)] = 50,
                offset: Annotated[int, Query(ge=0, le=100_000)] = 0) -> list[AuditEvent]:
    total = db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.user_id == user.id)) or 0
    set_total(response, total)
    q = (select(AuditEvent).where(AuditEvent.user_id == user.id)
         .order_by(AuditEvent.created_at.desc(), AuditEvent.id).offset(offset).limit(limit))
    return list(db.scalars(q))
