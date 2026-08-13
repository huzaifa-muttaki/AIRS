from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import RiskLevel, ValidationVerdict
from app.models.mixins import UUIDPrimaryKeyMixin


class ValidationReport(UUIDPrimaryKeyMixin, Base):
    """Direct backend of the frontend's `ValidationReport` type
    (src/types/report.ts). `EngineeringSignals` is kept as columns on
    this row (not a separate table — see BACKEND_ARCHITECTURE.md
    Architectural Decision, and this phase's explicit instruction not to
    add a separate EngineeringSignal table), matching the frontend's
    "always fully populated, fixed 11-field object" expectation.

    Created once, at REPORT_GENERATED; immutable after creation — a
    re-run creates a new ValidationJob + ValidationReport, never mutates
    an old one (the readinessTrend chart depends on this history).

    Not populated by anything in Phase 2 — no component that computes a
    real report exists yet. Signal columns are nullable so the row shape
    exists ahead of the engine that will fill it in.
    """

    __tablename__ = "validation_reports"

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_jobs.id"), nullable=False, unique=True)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lines_analyzed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cloud_cost_risk: Mapped[RiskLevel] = mapped_column(SAEnum(RiskLevel), nullable=False, default=RiskLevel.LOW)
    score_delta_since_last_run: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scoring_profile_version: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # --- EngineeringSignals (src/types/report.ts) — all 11 fields ---
    deployment_confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_status: Mapped[ValidationVerdict | None] = mapped_column(SAEnum(ValidationVerdict), nullable=True)
    runtime_stability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    architecture_health: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dependency_health: Mapped[int | None] = mapped_column(Integer, nullable=True)
    security_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    maintainability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resource_efficiency: Mapped[int | None] = mapped_column(Integer, nullable=True)
    technical_debt_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    critical_findings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    human_attention_required_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # --- Section summaries (src/types/report.ts) ---
    static_analysis_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    dependency_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    runtime_analysis_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    project: Mapped["Project"] = relationship(foreign_keys=[project_id])
    ai_explanations: Mapped[list["AIExplanation"]] = relationship(
        back_populates="report", cascade="all, delete-orphan", order_by="AIExplanation.created_at"
    )
