from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.user import User


class ProjectNotFoundError(Exception):
    """Raised for both "doesn't exist" and "not owned by this user" —
    deliberately the same error/status code for both (404), so a probing
    caller can't distinguish "not yours" from "doesn't exist"."""


# Distinguishes "caller didn't pass this argument, leave the column
# alone" from "caller explicitly wants this column set to None" — needed
# specifically for deployment_confidence/validation_status, since a
# completed job can legitimately need to CLEAR a project's previous real
# score back to None (e.g. an "Insufficient Evidence" result following a
# prior real one). Every other param here still uses plain `None` as
# "don't touch," unchanged — only these two fields ever need to be
# explicitly nulled by a caller.
_UNSET = object()


class ProjectService:
    @staticmethod
    def create(db: Session, *, owner: User, name: str, repository: str = "") -> Project:
        """Foundational creation only — name/repository as given by the
        caller. Language/framework/techStack/linesOfCode detection is
        analysis-engine territory (a later phase) and are left at their
        honest defaults (empty/zero) here rather than fabricated."""
        project = Project(
            owner_id=owner.id,
            name=name,
            description="",
            repository=repository,
            language="",
            framework="",
            tech_stack=[],
            lines_of_code=0,
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return project

    @staticmethod
    def list_for_owner(db: Session, owner: User) -> list[Project]:
        return (
            db.query(Project)
            .filter(Project.owner_id == owner.id)
            .order_by(Project.created_at.desc())
            .all()
        )

    @staticmethod
    def get_owned(db: Session, project_id: str, owner: User) -> Project:
        project = db.get(Project, project_id)
        if project is None or project.owner_id != owner.id:
            raise ProjectNotFoundError(project_id)
        return project

    @staticmethod
    def get_latest_file(db: Session, project: Project) -> ProjectFile | None:
        return (
            db.query(ProjectFile)
            .filter(ProjectFile.project_id == project.id)
            .order_by(ProjectFile.created_at.desc())
            .first()
        )

    @staticmethod
    def update_latest_run(
        db: Session,
        project: Project,
        *,
        job_id: str | None = None,
        job_stage=None,
        report_id: str | None = None,
        deployment_confidence=_UNSET,
        validation_status=_UNSET,
        cloud_cost_risk=None,
        last_validated_at: str | None = None,
    ) -> Project:
        """Keeps the denormalized "latest run" columns in sync — see the
        note on Project.latest_job_id in app/models/project.py. Called by
        ValidationJobService/ReportService, never mutated directly by a
        router. `deployment_confidence`/`validation_status` default to
        the `_UNSET` sentinel (not `None`) so a caller can explicitly
        clear either back to `None` — e.g. a completed job that resulted
        in "Insufficient Evidence" must overwrite a project's previous
        real score, not silently leave it stale — while a caller that
        simply omits them (e.g. the job-start call in app/api/validation.py,
        which only updates job_id/job_stage) still leaves them untouched."""
        if job_id is not None:
            project.latest_job_id = job_id
        if job_stage is not None:
            project.latest_job_stage = job_stage
        if report_id is not None:
            project.latest_report_id = report_id
        if deployment_confidence is not _UNSET:
            project.deployment_confidence = deployment_confidence
        if validation_status is not _UNSET:
            project.latest_validation_status = validation_status
        if cloud_cost_risk is not None:
            project.cloud_cost_risk = cloud_cost_risk
        if last_validated_at is not None:
            project.last_validated_at = last_validated_at
        db.add(project)
        db.commit()
        db.refresh(project)
        return project
