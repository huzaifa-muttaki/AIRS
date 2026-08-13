"""Mirrors `src/types/user.ts` exactly."""

from app.schemas.base import CamelModel


class UserOut(CamelModel):
    id: str
    name: str
    initials: str
    email: str
    role: str
