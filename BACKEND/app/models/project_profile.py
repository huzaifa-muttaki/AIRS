from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum as SAEnum, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import DetectionConfidence, ProjectType
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ProjectProfile(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """The "Project Understanding" result for a project — what AIRS
    believes the uploaded project actually is, evidence-based, produced
    by app/analysis/profile/detector.py. Deliberately separate from
    ValidationReport: this describes the project itself, not the outcome
    of any particular validation run. One row per project, replaced
    in place whenever a newer upload is (re-)detected — not an
    append-only history."""

    __tablename__ = "project_profiles"

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False, unique=True, index=True)

    primary_language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    detected_languages: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    framework: Mapped[str | None] = mapped_column(String(100), nullable=True)
    project_type: Mapped[ProjectType] = mapped_column(SAEnum(ProjectType), nullable=False, default=ProjectType.UNKNOWN)
    entry_point: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dependency_manifest: Mapped[str | None] = mapped_column(String(500), nullable=True)
    test_framework: Mapped[str | None] = mapped_column(String(100), nullable=True)
    build_system: Mapped[str | None] = mapped_column(String(100), nullable=True)
    package_manager: Mapped[str | None] = mapped_column(String(50), nullable=True)
    docker_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deployment_config_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    environment_variables_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detection_confidence: Mapped[DetectionConfidence] = mapped_column(
        SAEnum(DetectionConfidence), nullable=False, default=DetectionConfidence.LOW
    )
    # list[EvidenceItem]-shaped dicts — see app/schemas/project_profile.py
    # for the shape this is validated/serialized against on the way out.
    evidence: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    detector_version: Mapped[str] = mapped_column(String(20), nullable=False)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    project: Mapped["Project"] = relationship(foreign_keys=[project_id])
    components: Mapped[list["ProjectComponent"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
