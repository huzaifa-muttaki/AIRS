from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.deployment_validation import ValidationMatrixOut
from app.schemas.mappers import validation_job_to_schema, validation_matrix_to_schema
from app.schemas.validation import ValidationJobOut
from app.services.deployment_validation_service import DeploymentValidationService, ValidationMatrixNotFoundError
from app.models.enums import JobStatus, PipelineStage
from app.services.project_service import ProjectNotFoundError, ProjectService
from app.services.validation_job_service import (
    ValidationJobAlreadyTerminalError,
    ValidationJobNotFoundError,
    ValidationJobService,
)
from app.worker.tasks import run_pipeline

router = APIRouter(tags=["validation"])


@router.post(
    "/projects/{project_id}/validation",
    response_model=ValidationJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_validation(
    project_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationJobOut:
    try:
        project = ProjectService.get_owned(db, project_id, current_user)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found") from exc

    project_file = ProjectService.get_latest_file(db, project)
    if project_file is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Project has no uploaded source to validate",
        )

    # One active job per project at a time — BACKEND_ARCHITECTURE.md §6,
    # Open Question 11. Enforced here, not just documented. list_for_owner
    # reconciles stalled jobs first, so a job whose worker died no longer
    # blocks new runs forever.
    existing = ValidationJobService.list_for_owner(db, current_user, project_id=project_id, limit=1)
    if existing and existing[0].status == JobStatus.RUNNING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A validation job is already running for this project. Cancel it first to start a new one.",
        )

    job = ValidationJobService.create_job(db, project=project, project_file=project_file, created_by=current_user)

    ProjectService.update_latest_run(db, project, job_id=job.id, job_stage=job.current_stage)

    try:
        result = run_pipeline.delay(job.id)
    except Exception as exc:  # noqa: BLE001 — kombu raises OperationalError, but any dispatch failure means the same thing
        # The broker is unreachable, so the pipeline will never start.
        # Fail the just-created job immediately with a clear reason
        # rather than leaving it stuck at "queued" forever.
        ValidationJobService.fail_stage(
            db,
            job.id,
            PipelineStage.QUEUED,
            error="Could not queue the analysis — the job broker (Redis) is unavailable. Try again shortly.",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not start analysis — the job queue is temporarily unavailable. Please try again in a moment.",
        ) from exc

    job = ValidationJobService.set_pipeline_task_id(db, job.id, result.id)

    return validation_job_to_schema(job)


@router.get("/validation/{job_id}", response_model=ValidationJobOut)
def get_validation_job(
    job_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationJobOut:
    try:
        job = ValidationJobService.get_owned(db, job_id, current_user)
    except ValidationJobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validation job not found") from exc
    return validation_job_to_schema(job)


@router.post("/validation/{job_id}/cancel", response_model=ValidationJobOut)
def cancel_validation_job(
    job_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationJobOut:
    try:
        job = ValidationJobService.get_owned(db, job_id, current_user)
    except ValidationJobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validation job not found") from exc

    try:
        job = ValidationJobService.cancel(db, job)
    except ValidationJobAlreadyTerminalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Job is already finished") from exc

    return validation_job_to_schema(job)


@router.get("/validation/{job_id}/deployment-readiness", response_model=ValidationMatrixOut)
def get_deployment_readiness(
    job_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationMatrixOut:
    """Phase 2 — the Deployment Validation Engine's result for this job.
    404 both when the job doesn't exist/isn't owned by this user, and
    when deployment validation hasn't produced a matrix yet (it's
    dispatched async right after report generation — that's a real,
    normal "not yet", not an error)."""
    try:
        matrix = DeploymentValidationService.get_for_job(db, job_id, current_user)
    except ValidationMatrixNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment readiness not available yet") from exc
    return validation_matrix_to_schema(matrix)
