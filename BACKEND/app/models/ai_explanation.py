from sqlalchemy import Enum as SAEnum, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AIExplanationStatus
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class AIExplanation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One row per AI explanation *attempt* (not per report) — a retry
    creates a new row, never an update, for a full audit trail of every
    attempt whether it succeeded or not. See BACKEND_ARCHITECTURE.md §13.
    `ValidationReport.aiExplanation` (the frontend field) is served as
    the latest row's `output_text`.

    Not populated by anything in Phase 2 — no AI provider is wired up
    yet.
    """

    __tablename__ = "ai_explanations"

    report_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_reports.id"), nullable=False, index=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_template_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    input_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[AIExplanationStatus] = mapped_column(SAEnum(AIExplanationStatus), nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    report: Mapped["ValidationReport"] = relationship(back_populates="ai_explanations")
