from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    seconds_until_expiry,
    verify_password,
)
from app.core.token_blocklist import revoke
from app.models.user import User
from app.services.user_service import UserService

settings = get_settings()


class AuthError(Exception):
    """Raised for any authentication failure. The API layer translates
    this into a 401, never leaking whether the email or the password
    was wrong."""


class AuthService:
    @staticmethod
    def authenticate(db: Session, email: str, password: str) -> User:
        user = UserService.get_by_email(db, email)
        if (
            user is None
            or not user.is_active
            # A Google-only account has no password to check at all —
            # this must be checked before verify_password, which cannot
            # accept a None hash.
            or user.hashed_password is None
            or not verify_password(password, user.hashed_password)
        ):
            raise AuthError("Invalid email or password")
        return user

    @staticmethod
    def authenticate_google(db: Session, google_id_token_str: str) -> User:
        """Verifies a Google-issued ID token server-side (signature,
        expiry, audience) via the official google-auth library — no
        client secret involved anywhere in this flow, only the public
        Client ID configured as the expected audience. Links to an
        existing password account by email, or creates a new
        Google-only account, but ONLY once email_verified has been
        confirmed true on the token itself — an unverified email claim
        is never sufficient to link or create an account."""
        if not settings.google_client_id:
            raise AuthError("Google sign-in is not configured")

        try:
            claims = google_id_token.verify_oauth2_token(
                google_id_token_str, google_requests.Request(), settings.google_client_id
            )
        except (GoogleAuthError, ValueError) as exc:
            raise AuthError("Invalid Google credential") from exc

        if not claims.get("email_verified"):
            raise AuthError("Google account email is not verified")

        email = claims.get("email")
        sub = claims.get("sub")
        if not email or not sub:
            raise AuthError("Invalid Google credential")

        user = UserService.get_or_create_google_user(
            db, google_id=sub, email=email, name=claims.get("name") or email
        )
        if not user.is_active:
            raise AuthError("Account is disabled")
        return user

    @staticmethod
    def issue_tokens(user: User) -> tuple[str, str]:
        return create_access_token(user.id), create_refresh_token(user.id)

    @staticmethod
    def refresh(db: Session, refresh_token: str) -> tuple[str, str]:
        try:
            payload = decode_token(refresh_token, expected_type="refresh")
        except TokenError as exc:
            raise AuthError(str(exc)) from exc

        user = UserService.get_by_id(db, payload["sub"])
        if user is None or not user.is_active:
            raise AuthError("User not found")

        # Rotation: the old refresh token is revoked as soon as it's used,
        # so a leaked-and-later-stolen refresh token can't be replayed.
        revoke(payload["jti"], seconds_until_expiry(payload))
        return AuthService.issue_tokens(user)

    @staticmethod
    def logout(access_token_payload: dict) -> None:
        revoke(access_token_payload["jti"], seconds_until_expiry(access_token_payload))
