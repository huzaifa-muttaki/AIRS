from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum as SAEnum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import CheckCategory, CheckStatus, ComponentRole, DeploymentReadinessVerdict
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ValidationMatrix(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """The Deployment Validation Engine's (Phase 2) persisted result for
    one ValidationJob — deliberately a sibling of ValidationReport, not
    a redesign of it. One matrix per job, produced by
    app/analysis/deployment/engine.py and dispatched automatically after
    the existing generate_report_task succeeds (app/worker/tasks.py)."""

    __tablename__ = "validation_matrices"

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_jobs.id"), nullable=False, unique=True, index=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False, index=True)

    verdict: Mapped[DeploymentReadinessVerdict] = mapped_column(SAEnum(DeploymentReadinessVerdict), nullable=False)
    verdict_reason: Mapped[str] = mapped_column(Text, nullable=False)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)

    # Milestone 4 — the language-neutral Software Readiness Score (0..100,
    # or NULL = "insufficient evidence to score"). `readiness_detail` is
    # the full per-dimension breakdown (readiness_score.py's
    # ReadinessScore.as_dict()). Distinct from the deployment verdict
    # above: a matrix can be NOT_READY with a high readiness_score, or
    # READY with readiness_score NULL.
    readiness_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    readiness_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    checks: Mapped[list["ValidationCheck"]] = relationship(back_populates="matrix", cascade="all, delete-orphan")


class ValidationCheck(UUIDPrimaryKeyMixin, Base):
    """One row of the Validation Matrix — see
    app/analysis/deployment/contracts.py's CheckResult, the in-memory
    shape this is persisted from."""

    __tablename__ = "validation_checks"

    matrix_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_matrices.id"), nullable=False, index=True)

    check_id: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[CheckCategory] = mapped_column(SAEnum(CheckCategory), nullable=False)
    status: Mapped[CheckStatus] = mapped_column(SAEnum(CheckStatus), nullable=False)
    applicable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    blocking: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Real, shown evidence that never moves the verdict — see
    # app/analysis/deployment/contracts.py and evaluator.py.
    advisory: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # Which detected component this check ran against — None for
    # project-wide checks (Docker, security, environment config) that
    # aren't scoped to any one component. Denormalized (role/language
    # alongside the id) so the frontend can group/label checks without
    # an extra join, matching this table's existing "no joins needed to
    # render a row" convention.
    component_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("project_components.id"), nullable=True)
    component_role: Mapped[ComponentRole | None] = mapped_column(SAEnum(ComponentRole), nullable=True)
    component_language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Bounded — see app/analysis/deployment/contracts.py's truncate_text().
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    matrix: Mapped["ValidationMatrix"] = relationship(back_populates="checks")
