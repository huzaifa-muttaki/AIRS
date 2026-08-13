from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import JobOutcome, JobStatus, PipelineStage, StageStatus
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ValidationJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "validation_jobs"

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id"), nullable=False, index=True)
    project_file_id: Mapped[str] = mapped_column(String(36), ForeignKey("project_files.id"), nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)

    status: Mapped[JobStatus] = mapped_column(SAEnum(JobStatus), nullable=False, default=JobStatus.CREATED)
    current_stage: Mapped[PipelineStage] = mapped_column(
        SAEnum(PipelineStage), nullable=False, default=PipelineStage.CREATED
    )
    outcome: Mapped[JobOutcome | None] = mapped_column(SAEnum(JobOutcome), nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Not a DB-enforced FK — see the matching note on Project.latest_job_id;
    # ValidationReport.job_id (defined on the report side) is the real
    # constraint, this is a convenience pointer set once the report exists.
    report_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The Celery AsyncResult id for the `run_pipeline` task dispatched at
    # creation — lets cancel() call celery_app.control.revoke() on the
    # actual running task, not just edit DB rows.
    pipeline_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The currently-running sandbox container's id (Docker container IDs
    # are 64-char hex), set the moment a container starts and cleared in
    # its cleanup finally-block. revoke()-ing pipeline_task_id can't stop
    # a container already running (it only prevents a not-yet-started
    # task from starting) — this is what lets cancel() find and force-stop
    # an actual live container instead of leaving it orphaned until the
    # next janitor sweep.
    active_container_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="jobs", foreign_keys=[project_id])
    project_file: Mapped["ProjectFile"] = relationship(foreign_keys=[project_file_id])
    stages: Mapped[list["ValidationStage"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="ValidationStage.sequence"
    )


class ValidationStage(UUIDPrimaryKeyMixin, Base):
    """One row per pipeline stage per job — the progress/audit trail.
    See BACKEND_ARCHITECTURE.md §4-5. Deliberately normalized rather than
    JSONB-on-job so per-stage timestamps/retries/errors are queryable."""

    __tablename__ = "validation_stages"

    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("validation_jobs.id"), nullable=False, index=True)
    # Explicit pipeline position — NOT inferred from `id` (a random UUID,
    # so ordering by it is effectively random) or from timestamps (a
    # `pending` stage has no `started_at` yet). This is the only correct
    # way to reconstruct stage order.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stage: Mapped[PipelineStage] = mapped_column(SAEnum(PipelineStage), nullable=False)
    status: Mapped[StageStatus] = mapped_column(SAEnum(StageStatus), nullable=False, default=StageStatus.PENDING)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    job: Mapped["ValidationJob"] = relationship(back_populates="stages")
