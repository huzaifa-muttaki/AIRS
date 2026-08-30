from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import PipelineStage
from app.models.mixins import UUIDPrimaryKeyMixin


class AnalysisResult(UUIDPrimaryKeyMixin, Base):
    """Raw tool output, one row per tool invocation per job — the
    evidence trail behind every Finding and every EngineeringSignal.
    See BACKEND_ARCHITECTURE.md §5, §8, §9. Immutable once written.

    Not populated by anything in Phase 2 — the analysis tools that would
    write these rows do not exist yet. This is persistence-ready only.
    """

    __tablename__ = "analysis_results"

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_jobs.id"), nullable=False, index=True)
    stage: Mapped[PipelineStage] = mapped_column(SAEnum(PipelineStage), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Which language's analysis this row belongs to ("Python" /
    # "JavaScript" / "TypeScript" / ...). Nullable: pre-multi-language
    # rows and non-static stages don't set it.
    language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    raw_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    findings: Mapped[list["Finding"]] = relationship(back_populates="analysis_result")
