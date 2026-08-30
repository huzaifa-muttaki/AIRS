from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.enums import JobOutcome, JobStatus, PipelineStage, RiskLevel, StageStatus, ValidationVerdict
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.user import User
from app.models.validation_job import ValidationJob, ValidationStage
from app.services.project_service import ProjectService

settings = get_settings()

STALLED_JOB_ERROR = (
    "Analysis stopped responding — no pipeline stage reported progress within the expected "
    "time. This usually means the worker process was restarted or killed mid-run. "
    "Start a new analysis to try again."
)

# The trackable pipeline stages, in order — matches the Celery chain
# named in BACKEND_ARCHITECTURE.md §4, plus the initial QUEUED
# transition. CREATED and COMPLETED are job-level status markers, not
# stages with their own work, so they don't get a ValidationStage row.
TRACKABLE_STAGES: list[PipelineStage] = [
    PipelineStage.QUEUED,
    PipelineStage.STATIC_ANALYSIS,
    PipelineStage.DEPENDENCY_VALIDATION,
    PipelineStage.SANDBOX_EXECUTION,
    PipelineStage.RUNTIME_ANALYSIS,
    PipelineStage.SIGNAL_AGGREGATION,
    PipelineStage.DEPLOYMENT_ASSESSMENT,
    PipelineStage.AI_EXPLANATION,
    PipelineStage.REPORT_GENERATED,
]


class ValidationJobNotFoundError(Exception):
    pass


class ValidationJobAlreadyTerminalError(Exception):
    pass


class ValidationJobService:
    @staticmethod
    def create_job(db: Session, *, project: Project, project_file: ProjectFile, created_by: User) -> ValidationJob:
        """Creates the ValidationJob + ValidationStage rows representing
        a freshly-queued run. Deliberately does NOT dispatch a Celery
        task for the pipeline itself — `run_pipeline` doesn't exist yet
        (that's a later phase; see app/worker/tasks.py). This method
        only creates the persistence shape that pipeline will eventually
        update, per this phase's explicit "create real DB record, queue
        placeholder infrastructure, no fabricated analysis" scope.
        """
        job = ValidationJob(
            project_id=project.id,
            project_file_id=project_file.id,
            created_by=created_by.id,
            status=JobStatus.RUNNING,
            current_stage=PipelineStage.QUEUED,
            outcome=None,
            started_at=datetime.now(timezone.utc),
        )
        db.add(job)
        db.flush()  # assigns job.id without committing yet

        for i, stage in enumerate(TRACKABLE_STAGES):
            db.add(
                ValidationStage(
                    job_id=job.id,
                    sequence=i,
                    stage=stage,
                    status=StageStatus.IN_PROGRESS if i == 0 else StageStatus.PENDING,
                    started_at=datetime.now(timezone.utc) if i == 0 else None,
                )
            )

        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def get_owned(db: Session, job_id: str, owner: User) -> ValidationJob:
        job = db.get(ValidationJob, job_id)
        if job is None or job.project.owner_id != owner.id:
            raise ValidationJobNotFoundError(job_id)
        # Lazy self-heal: a job whose worker died gets force-failed here,
        # on the same poll the frontend uses to watch progress — so it
        # never shows an eternally-"running" job behind a frozen bar.
        return ValidationJobService.reconcile_if_stale(db, job)

    @staticmethod
    def list_for_owner(db: Session, owner: User, *, project_id: str | None = None, limit: int = 50) -> list[ValidationJob]:
        limit = max(1, min(limit, 200))
        query = db.query(ValidationJob).join(Project).filter(Project.owner_id == owner.id)
        if project_id:
            query = query.filter(ValidationJob.project_id == project_id)
        jobs = query.order_by(ValidationJob.created_at.desc()).limit(limit).all()
        for job in jobs:
            ValidationJobService.reconcile_if_stale(db, job)
        return jobs

    @staticmethod
    def cancel(db: Session, job: ValidationJob) -> ValidationJob:
        if job.outcome is not None or job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            raise ValidationJobAlreadyTerminalError(job.id)

        job.outcome = JobOutcome.CANCELLED
        job.status = JobStatus.CANCELLED
        job.completed_at = datetime.now(timezone.utc)

        for stage in job.stages:
            if stage.status in (StageStatus.PENDING, StageStatus.IN_PROGRESS):
                stage.status = StageStatus.FAILED
                stage.error = "Cancelled by user"
                stage.completed_at = job.completed_at

        if job.pipeline_task_id:
            # Best-effort: reliably stops the task if it hasn't started
            # yet, but Celery can't forcibly interrupt a stage task
            # already mid-work. Each stage task also re-checks
            # job.status == RUNNING before doing any work (see
            # app/worker/tasks.py) — that DB-state check, not this
            # revoke call, is what actually guarantees a cancelled job
            # stops advancing.
            from app.worker.celery_app import celery_app

            celery_app.control.revoke(job.pipeline_task_id, terminate=True)

        if job.active_container_id:
            # revoke() above can't touch a Docker container a task
            # already spawned — dispatched on the worker (guaranteed
            # Docker access; the API process never touches Docker
            # directly) so a live sandbox run gets force-stopped instead
            # of sitting there until the next janitor sweep.
            from app.worker.tasks import force_stop_container_task

            force_stop_container_task.delay(job.active_container_id)
            job.active_container_id = None

        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def set_pipeline_task_id(db: Session, job_id: str, task_id: str) -> ValidationJob:
        job = db.get(ValidationJob, job_id)
        job.pipeline_task_id = task_id
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def start_stage(db: Session, job_id: str, stage: PipelineStage) -> ValidationJob | None:
        """Marks `stage`'s ValidationStage row in_progress and updates the
        job's denormalized current_stage. No-ops (returns None) if the job
        is missing or already terminal — a worker task should stop, not
        overwrite a cancellation/failure that happened concurrently.

        Also closes out whatever stage was previously `in_progress` (e.g.
        `QUEUED`, marked in_progress at job creation) as `completed` —
        starting the next stage is what "the previous one finished"
        means here, so no stage is left permanently in_progress once the
        pipeline has moved on."""
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return None

        now = datetime.now(timezone.utc)
        for other in job.stages:
            if other.stage != stage and other.status == StageStatus.IN_PROGRESS:
                other.status = StageStatus.COMPLETED
                other.completed_at = now

        stage_row = next((s for s in job.stages if s.stage == stage), None)
        if stage_row is not None:
            stage_row.status = StageStatus.IN_PROGRESS
            stage_row.started_at = now
        job.current_stage = stage

        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def complete_stage(db: Session, job_id: str, stage: PipelineStage, detail: str) -> ValidationJob | None:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return None

        stage_row = next((s for s in job.stages if s.stage == stage), None)
        if stage_row is not None:
            stage_row.status = StageStatus.COMPLETED
            stage_row.completed_at = datetime.now(timezone.utc)
            stage_row.detail = detail

        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def fail_stage(db: Session, job_id: str, stage: PipelineStage, error: str) -> ValidationJob | None:
        """Fails the stage AND terminates the whole job — a stage this
        phase can't recover from means the job can no longer be trusted,
        matching how cancel() already treats "stop everything"."""
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return None

        now = datetime.now(timezone.utc)
        stage_row = next((s for s in job.stages if s.stage == stage), None)
        if stage_row is not None:
            stage_row.status = StageStatus.FAILED
            stage_row.completed_at = now
            stage_row.error = error

        job.status = JobStatus.FAILED
        job.outcome = JobOutcome.FAILED
        job.completed_at = now

        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def _last_activity_at(job: ValidationJob) -> datetime | None:
        """The most recent moment this job demonstrably made progress —
        the latest stage start/finish, falling back to the job's own
        start. Used by the stall watchdog; a job whose newest stage
        timestamp is far in the past has a worker that is no longer
        touching it."""
        stamps = [job.started_at]
        for stage in job.stages:
            stamps.extend([stage.started_at, stage.completed_at])
        real = [s for s in stamps if s is not None]
        if not real:
            return None
        # Normalize to aware UTC — SQLite round-trips these as naive.
        return max(s if s.tzinfo else s.replace(tzinfo=timezone.utc) for s in real)

    @staticmethod
    def reconcile_if_stale(
        db: Session, job: ValidationJob, *, stale_after_seconds: int | None = None
    ) -> ValidationJob:
        """If `job` is still RUNNING but hasn't advanced a stage within
        the stall window, force-fail it with an explanatory error so the
        frontend stops polling a job whose worker died. A no-op for any
        job that is terminal or genuinely still progressing. Called on
        every job read (lazy self-healing) and by the beat sweep."""
        if job.status != JobStatus.RUNNING:
            return job

        threshold = stale_after_seconds or settings.job_stale_after_seconds
        last = ValidationJobService._last_activity_at(job)
        if last is None:
            return job
        if datetime.now(timezone.utc) - last < timedelta(seconds=threshold):
            return job

        now = datetime.now(timezone.utc)
        for stage in job.stages:
            if stage.status in (StageStatus.PENDING, StageStatus.IN_PROGRESS):
                stage.status = StageStatus.FAILED
                stage.error = STALLED_JOB_ERROR
                stage.completed_at = now
        job.status = JobStatus.FAILED
        job.outcome = JobOutcome.FAILED
        job.completed_at = now
        if job.active_container_id:
            # A container this dead job may have leaked — hand it to the
            # worker to force-remove (best-effort; the janitor sweep is
            # the backstop). Import locally to keep the worker optional
            # for the API process.
            try:
                from app.worker.tasks import force_stop_container_task

                force_stop_container_task.delay(job.active_container_id)
            except Exception:  # noqa: BLE001 — never let cleanup dispatch block reconciliation
                pass
            job.active_container_id = None
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def reconcile_all_stale(db: Session) -> list[str]:
        """Beat-sweep counterpart to reconcile_if_stale — catches stalled
        jobs nobody is currently polling. Returns the ids it failed."""
        running = db.query(ValidationJob).filter(ValidationJob.status == JobStatus.RUNNING).all()
        failed: list[str] = []
        for job in running:
            before = job.status
            ValidationJobService.reconcile_if_stale(db, job)
            if job.status != before:
                failed.append(job.id)
        return failed

    @staticmethod
    def complete_job(
        db: Session,
        job_id: str,
        report_id: str,
        *,
        deployment_confidence: int | None = None,
        validation_status: ValidationVerdict | None = None,
        cloud_cost_risk: RiskLevel | None = None,
    ) -> ValidationJob | None:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return None

        job.report_id = report_id
        job.status = JobStatus.COMPLETED
        job.outcome = JobOutcome.PASSED
        job.current_stage = PipelineStage.COMPLETED
        job.completed_at = datetime.now(timezone.utc)

        db.add(job)
        db.commit()
        db.refresh(job)

        ProjectService.update_latest_run(
            db,
            job.project,
            report_id=report_id,
            job_stage=job.current_stage,
            deployment_confidence=deployment_confidence,
            validation_status=validation_status,
            cloud_cost_risk=cloud_cost_risk,
            last_validated_at=job.completed_at.isoformat(),
        )
        return job
