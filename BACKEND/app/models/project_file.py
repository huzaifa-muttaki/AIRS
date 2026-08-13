from sqlalchemy import BigInteger, Enum as SAEnum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ProjectSource
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ProjectFile(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One row per upload event (not per project) — a project can be
    re-validated after code changes, and each ValidationJob references
    exactly which snapshot it validated, for reproducibility. See
    BACKEND_ARCHITECTURE.md §5."""

    __tablename__ = "project_files"

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(500), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[ProjectSource] = mapped_column(SAEnum(ProjectSource), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(500), nullable=False)

    project: Mapped["Project"] = relationship(back_populates="files", foreign_keys=[project_id])
