from sqlalchemy import JSON, Enum as SAEnum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ComponentRole, ProjectType
from app.models.mixins import UUIDPrimaryKeyMixin


class ProjectComponent(UUIDPrimaryKeyMixin, Base):
    """One detected component of a project — e.g. "the frontend" or
    "the backend" of a full-stack upload. See
    app/analysis/profile/detector.py's ComponentResult, the in-memory
    shape this is persisted from. A single-language project still gets
    exactly one row here (root_path=""), so every existing single-
    component profile has an identical shape to before, just one level
    deeper."""

    __tablename__ = "project_components"

    profile_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_profiles.id"), nullable=False, index=True)

    role: Mapped[ComponentRole] = mapped_column(SAEnum(ComponentRole), nullable=False, default=ComponentRole.UNKNOWN)
    # "" for the project root itself, else e.g. "frontend" — where this
    # component's own files actually live, so executors know which
    # subdirectory to scope commands to.
    root_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    primary_language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    detected_languages: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    framework: Mapped[str | None] = mapped_column(String(100), nullable=True)
    project_type: Mapped[ProjectType] = mapped_column(SAEnum(ProjectType), nullable=False, default=ProjectType.UNKNOWN)
    entry_point: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dependency_manifest: Mapped[str | None] = mapped_column(String(500), nullable=True)
    test_framework: Mapped[str | None] = mapped_column(String(100), nullable=True)
    build_system: Mapped[str | None] = mapped_column(String(100), nullable=True)
    package_manager: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # The command AIRS would use to start this component as a long-running
    # service — a `Procfile` "web:" line, a package.json "start" script,
    # or `python <entry>` / `node <entry>` for a detected HTTP service.
    # None when no safe, evidence-backed start command exists (the
    # non-Docker startup check then reports NOT_ASSESSED, never a guess).
    start_command: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    profile: Mapped["ProjectProfile"] = relationship(back_populates="components")
