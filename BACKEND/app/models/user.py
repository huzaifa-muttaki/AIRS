from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class User(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    # Nullable: a Google-only account (see google_id) has no password at all.
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Google's stable subject id ("sub" claim) — set only for accounts that
    # have signed in with Google at least once. Kept distinct from email so
    # a changed Google-side email doesn't orphan the link.
    google_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(100), nullable=False, default="Engineer")
    # Soft-delete only, per BACKEND_ARCHITECTURE.md §5 ("never hard-delete,
    # for audit-log referential integrity").
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    projects: Mapped[list["Project"]] = relationship(back_populates="owner")
