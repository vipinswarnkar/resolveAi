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
    response_model=AuthResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Log in with email and password",
)
def login(data: LoginRequest, db: DbSession, response: Response) -> AuthResponse:
    user, tokens = AuthService(db).login(data)
    return AuthResponse(user=UserOut.model_validate(user), tokens=_with_cookie(response, tokens))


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
             summary="Clear the refresh cookie on this browser (does not revoke other sessions)")
def logout(response: Response) -> Response:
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
    AuthService(db).change_password(user, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, summary="Delete my account and data")
def delete_me(data: DeleteAccountRequest, user: CurrentUser, db: DbSession) -> Response:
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
