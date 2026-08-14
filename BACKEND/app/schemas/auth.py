"""
Auth request/response schemas. These have no frontend TypeScript
counterpart today — the frontend's Login page simulates auth locally and
never calls a real endpoint (see `src/pages/Login.tsx`) — so shapes here
follow REST convention rather than an existing contract. `POST
/auth/login`'s response shape matches BACKEND_ARCHITECTURE.md §6 exactly.
"""

from pydantic import EmailStr, Field

from app.schemas.base import CamelModel


class RegisterRequest(CamelModel):
    email: EmailStr
    password: str = Field(min_length=8)
    name: str


class LoginRequest(CamelModel):
    email: EmailStr
    password: str


class TokenResponse(CamelModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(CamelModel):
    refresh_token: str


class GoogleAuthRequest(CamelModel):
    id_token: str
