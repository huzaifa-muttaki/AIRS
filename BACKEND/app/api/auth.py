"""
Auth routes. `POST /auth/register` and `POST /auth/refresh` are not in
BACKEND_ARCHITECTURE.md §6's endpoint list (that list only names
login/logout/me) — they're added here as necessary supporting
infrastructure: there is no way to create a user to log in as, or to
exercise "refresh token foundation" (explicitly requested by this
phase's brief), without them. Both are additive to the documented
contract, not a deviation from it.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_token_payload, get_current_user, get_db
from app.models.user import User
from app.schemas.auth import GoogleAuthRequest, LoginRequest, RefreshRequest, RegisterRequest, TokenResponse
from app.schemas.user import UserOut
from app.services.auth_service import AuthError, AuthService
from app.services.user_service import UserService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> UserOut:
    if UserService.get_by_email(db, payload.email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    user = UserService.create(db, email=payload.email, password=payload.password, name=payload.name)
    return UserService.to_schema(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        user = AuthService.authenticate(db, payload.email, payload.password)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    access_token, refresh_token = AuthService.issue_tokens(user)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/google", response_model=TokenResponse)
def google_login(payload: GoogleAuthRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Sign in (or sign up / link) with a Google-issued ID token. Returns
    the exact same TokenResponse shape as /auth/login — a Google-authenticated
    session is issued and refreshed through the same JWT pipeline as a
    password session, not a parallel one."""
    try:
        user = AuthService.authenticate_google(db, payload.id_token)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    access_token, refresh_token = AuthService.issue_tokens(user)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        access_token, refresh_token = AuthService.refresh(db, payload.refresh_token)
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token_payload: dict = Depends(get_current_token_payload)) -> None:
    AuthService.logout(token_payload)
    return None


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserService.to_schema(current_user)
