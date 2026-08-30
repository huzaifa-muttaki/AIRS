from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.deployment_validation import ValidationMatrixOut
from app.schemas.mappers import project_profile_to_schema, project_to_schema, validation_matrix_to_schema
from app.schemas.project import ProjectOut
from app.schemas.project_profile import ProjectProfileOut
from app.services.deployment_validation_service import DeploymentValidationService, ValidationMatrixNotFoundError
from app.services.project_profile_service import ProjectProfileNotFoundError, ProjectProfileService
from app.services.project_service import ProjectNotFoundError, ProjectService
from app.services.upload_service import UploadService
from app.worker.tasks import detect_project_profile_task

router = APIRouter(prefix="/projects", tags=["projects"])

MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500MB, matches the frontend's stated limit


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    name: str | None = Form(default=None),
    source: str | None = Form(default=None),
    source_ref: str | None = Form(default=None, alias="sourceRef"),
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectOut:
    """Backs `ProjectService.upload()` on the frontend (`POST /projects`
    in BACKEND_ARCHITECTURE.md §6). Accepts either a multipart file
    upload (zip) or a JSON-shaped form body describing a GitHub source —
    both arrive as form fields here so a single endpoint can serve both
    of `UploadProjectInput`'s branches (`src/types/project.ts`)."""

    if file is not None:
        content = await file.read()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Archive too large")
        project_file = UploadService.upload_zip(
            db,
            owner=current_user,
            name=name or file.filename or "Untitled Project",
            filename=file.filename or "upload.zip",
            content=content,
        )
        # Project Understanding layer — fire-and-forget, independent of
        # and before any validation job. Never blocks this response, and
        # a broker outage here must not fail the upload itself (the
        # profile is best-effort and can be re-derived on the next run).
        try:
            detect_project_profile_task.delay(project_file.id)
        except Exception:  # noqa: BLE001 — broker unreachable; upload still succeeded
            pass
    elif source == "github" and source_ref:
        project_file = UploadService.register_github_source(
            db, owner=current_user, name=name or source_ref, source_ref=source_ref
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either a file upload or source='github' with sourceRef",
        )

    return project_to_schema(project_file.project)


@router.get("", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> list[ProjectOut]:
    projects = ProjectService.list_for_owner(db, current_user)
    return [project_to_schema(p) for p in projects]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ProjectOut:
    try:
        project = ProjectService.get_owned(db, project_id, current_user)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found") from exc
    return project_to_schema(project)


@router.get("/{project_id}/profile", response_model=ProjectProfileOut)
def get_project_profile(
    project_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ProjectProfileOut:
    """Project Understanding result — 404 both when the project doesn't
    exist/isn't owned by this user, and when detection hasn't produced a
    profile yet (it runs async right after upload; there's a real,
    normal window where this is a legitimate "not yet" rather than an
    error)."""
    try:
        profile = ProjectProfileService.get_for_project(db, project_id, current_user)
    except ProjectProfileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project profile not available yet") from exc
    return project_profile_to_schema(profile)


@router.get("/{project_id}/deployment-readiness/latest", response_model=ValidationMatrixOut)
def get_latest_deployment_readiness(
    project_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationMatrixOut:
    """Phase 2 — mirrors GET /projects/{id}/reports/latest's shape
    exactly (app/api/reports.py) for the same reason: list/dashboard
    views want "the latest one for this project" without knowing a
    specific job_id."""
    try:
        matrix = DeploymentValidationService.get_latest_for_project(db, project_id, current_user)
    except ValidationMatrixNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment readiness not available yet") from exc
    return validation_matrix_to_schema(matrix)
