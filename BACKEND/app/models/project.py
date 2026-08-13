from sqlalchemy import JSON
from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import PipelineStage, RiskLevel, ValidationVerdict
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class Project(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "projects"

    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    repository: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    language: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    framework: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    tech_stack: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    lines_of_code: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Denormalized "latest run" pointers — mirrors the frontend's
    # already-denormalized Project fields exactly (src/types/project.ts),
    # kept in sync transactionally whenever a job reaches REPORT_GENERATED.
    # Deliberately NOT a DB-enforced ForeignKey: projects -> validation_jobs
    # -> projects would be a circular FK dependency between the two tables.
    # The reverse direction (ValidationJob.project_id, ValidationReport.job_id)
    # carries the real enforced constraint; these are pointer columns,
    # kept correct by the service layer, not the schema.
    latest_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    latest_job_stage: Mapped[PipelineStage | None] = mapped_column(SAEnum(PipelineStage), nullable=True)
    latest_report_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    deployment_confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latest_validation_status: Mapped[ValidationVerdict | None] = mapped_column(SAEnum(ValidationVerdict), nullable=True)
    cloud_cost_risk: Mapped[RiskLevel | None] = mapped_column(SAEnum(RiskLevel), nullable=True)
    last_validated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)  # ISO 8601 string

    owner: Mapped["User"] = relationship(back_populates="projects")
    files: Mapped[list["ProjectFile"]] = relationship(
        back_populates="project", foreign_keys="ProjectFile.project_id", cascade="all, delete-orphan"
    )
    jobs: Mapped[list["ValidationJob"]] = relationship(
        back_populates="project", foreign_keys="ValidationJob.project_id", cascade="all, delete-orphan"
    )
