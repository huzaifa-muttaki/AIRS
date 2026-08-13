from sqlalchemy.orm import Session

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


class AuthError(Exception):
    """Raised for any authentication failure. The API layer translates
    this into a 401, never leaking whether the email or the password
    was wrong."""


class AuthService:
    @staticmethod
    def authenticate(db: Session, email: str, password: str) -> User:
        user = UserService.get_by_email(db, email)
        if user is None or not user.is_active or not verify_password(password, user.hashed_password):
            raise AuthError("Invalid email or password")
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
