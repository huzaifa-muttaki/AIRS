from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.analysis.deployment.contracts import DEPLOYMENT_VALIDATION_ENGINE_VERSION, CheckResult
from app.analysis.deployment.evaluator import EvaluationResult
from app.models.deployment_validation import ValidationCheck, ValidationMatrix
from app.models.user import User
from app.models.validation_job import ValidationJob
from app.services.validation_job_service import ValidationJobNotFoundError, ValidationJobService


class ValidationMatrixNotFoundError(Exception):
    """Raised both when the job doesn't exist/isn't owned by this user,
    and when deployment validation genuinely hasn't produced a matrix
    yet (it's dispatched async right after report generation — there's
    a real, expected window where no row exists)."""


class DeploymentValidationService:
    @staticmethod
    def get_for_job(db: Session, job_id: str, owner: User) -> ValidationMatrix:
        try:
            job = ValidationJobService.get_owned(db, job_id, owner)
        except ValidationJobNotFoundError as exc:
            raise ValidationMatrixNotFoundError(job_id) from exc

        matrix = db.query(ValidationMatrix).filter(ValidationMatrix.job_id == job.id).first()
        if matrix is None:
            raise ValidationMatrixNotFoundError(job_id)
        return matrix

    @staticmethod
    def get_latest_for_project(db: Session, project_id: str, owner: User) -> ValidationMatrix:
        from app.services.project_service import ProjectNotFoundError, ProjectService

        try:
            project = ProjectService.get_owned(db, project_id, owner)
        except ProjectNotFoundError as exc:
            raise ValidationMatrixNotFoundError(project_id) from exc

        matrix = (
            db.query(ValidationMatrix)
            .filter(ValidationMatrix.project_id == project.id)
            .order_by(ValidationMatrix.created_at.desc())
            .first()
        )
        if matrix is None:
            raise ValidationMatrixNotFoundError(project_id)
        return matrix

    @staticmethod
    def persist(
        db: Session, job: ValidationJob, checks: list[CheckResult], evaluation: EvaluationResult
    ) -> ValidationMatrix:
        """One matrix per job — if deployment validation is ever re-run
        for the same job, replace it in place rather than accumulating
        duplicates, matching ProjectProfile's own upsert convention."""
        matrix = db.query(ValidationMatrix).filter(ValidationMatrix.job_id == job.id).first()
        if matrix is None:
            matrix = ValidationMatrix(job_id=job.id, project_id=job.project_id)
            db.add(matrix)
        else:
            matrix.checks.clear()

        matrix.verdict = evaluation.verdict
        matrix.verdict_reason = evaluation.reason
        matrix.engine_version = DEPLOYMENT_VALIDATION_ENGINE_VERSION

        for check in checks:
            matrix.checks.append(
                ValidationCheck(
                    check_id=check.check_id,
                    category=check.category,
                    status=check.status,
                    applicable=check.applicable,
                    blocking=check.blocking,
                    summary=check.summary,
                    evidence=check.evidence,
                    started_at=check.started_at,
                    completed_at=check.completed_at,
                    duration_ms=check.duration_ms,
                    component_id=check.component_id,
                    component_role=check.component_role,
                    component_language=check.component_language,
                )
            )

        db.commit()
        db.refresh(matrix)
        return matrix
