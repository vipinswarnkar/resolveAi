from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentUser, DbSession
from app.core.rate_limit import auth_rate_limit
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UpdateProfileRequest,
    UserOut,
    VerifyEmailRequest,
)
from app.services.auth import AuthService
from app.services.evidence import EvidenceService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
    summary="Create an account",
)
def register(data: RegisterRequest, db: DbSession) -> AuthResponse:
    user, tokens = AuthService(db).register(data)
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Log in with email and password",
)
def login(data: LoginRequest, db: DbSession) -> AuthResponse:
    user, tokens = AuthService(db).login(data)
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
    summary="Exchange a refresh token for a new token pair",
)
def refresh(data: RefreshRequest, db: DbSession) -> TokenResponse:
    return AuthService(db).refresh(data.refresh_token)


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
