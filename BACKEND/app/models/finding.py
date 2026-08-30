from sqlalchemy import Enum as SAEnum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import Effort, FindingCategory, Severity
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class Finding(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """The atomic normalized issue — what the frontend's
    `ValidationReport.recommendations: Recommendation[]` is served from
    directly. Deliberately doubles as "Recommendation": a separate
    curated/deduped table was considered and deferred, see
    BACKEND_ARCHITECTURE.md §5 (Architectural Decision 6).

    Not populated by anything in Phase 2 — see AnalysisResult docstring.
    """

    __tablename__ = "findings"

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_jobs.id"), nullable=False, index=True)
    analysis_result_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("analysis_results.id"), nullable=True
    )

    severity: Mapped[Severity] = mapped_column(SAEnum(Severity), nullable=False)
    # The analyzer's own severity label, verbatim (CVSS vector/score,
    # "MODERATE", etc.) — makes the normalization to `severity` auditable.
    raw_severity: Mapped[str | None] = mapped_column(String(120), nullable=True)
    category: Mapped[FindingCategory] = mapped_column(SAEnum(FindingCategory), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_tool: Mapped[str | None] = mapped_column(String(100), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    line_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    effort: Mapped[Effort] = mapped_column(SAEnum(Effort), nullable=False, default=Effort.MEDIUM)

    analysis_result: Mapped["AnalysisResult"] = relationship(back_populates="findings")
