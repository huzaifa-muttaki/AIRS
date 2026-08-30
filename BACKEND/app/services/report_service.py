from sqlalchemy.orm import Session

from app.models.finding import Finding
from app.models.project import Project
from app.models.user import User
from app.models.validation_report import ValidationReport


class ReportNotFoundError(Exception):
    pass


class ReportService:
    """Read-only for Phase 2 — nothing creates a real ValidationReport
    yet (that happens at REPORT_GENERATED, produced by the Signal
    Aggregation Engine + Report assembly step, neither of which exist
    until later phases). These methods are the read side the API
    contract needs, ready for that engine to start writing rows."""

    @staticmethod
    def get_owned(db: Session, report_id: str, owner: User) -> ValidationReport:
        report = db.get(ValidationReport, report_id)
        if report is None or report.project.owner_id != owner.id:
            raise ReportNotFoundError(report_id)
        return report

    @staticmethod
    def get_latest_for_project(db: Session, project_id: str, owner: User) -> ValidationReport:
        report = (
            db.query(ValidationReport)
            .join(Project, ValidationReport.project_id == Project.id)
            .filter(ValidationReport.project_id == project_id, Project.owner_id == owner.id)
            .order_by(ValidationReport.generated_at.desc())
            .first()
        )
        if report is None:
            raise ReportNotFoundError(project_id)
        return report

    @staticmethod
    def get_by_job_id(db: Session, job_id: str) -> ValidationReport | None:
        """No ownership check — callers use this after already having
        verified access to the parent job (e.g. the history listing)."""
        return db.query(ValidationReport).filter(ValidationReport.job_id == job_id).first()

    @staticmethod
    def get_findings_for_job(db: Session, job_id: str) -> list[Finding]:
        return db.query(Finding).filter(Finding.job_id == job_id).all()

    @staticmethod
    def list_recent_for_project(db: Session, project_id: str, *, limit: int = 12) -> list[ValidationReport]:
        """Oldest-first (chronological) so a caller can plot it directly
        as a trend without re-sorting. Capped — the dashboard sparkline
        only needs the recent shape, not the full history."""
        rows = (
            db.query(ValidationReport)
            .filter(ValidationReport.project_id == project_id)
            .order_by(ValidationReport.generated_at.desc())
            .limit(limit)
            .all()
        )
        return list(reversed(rows))
