from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.deployment_validation import ValidationMatrix
from app.models.user import User
from app.models.validation_report import ValidationReport
from app.schemas.mappers import job_to_history_entry, report_to_schema
from app.schemas.report import ValidationHistoryEntryOut, ValidationReportOut
from app.services.report_service import ReportNotFoundError, ReportService
from app.services.validation_job_service import ValidationJobService

router = APIRouter(tags=["reports"])


@router.get("/reports/{report_id}", response_model=ValidationReportOut)
def get_report(
    report_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationReportOut:
    try:
        report = ReportService.get_owned(db, report_id, current_user)
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found") from exc

    findings = ReportService.get_findings_for_job(db, report.job_id)
    return report_to_schema(report, findings)


@router.get("/projects/{project_id}/reports/latest", response_model=ValidationReportOut)
def get_latest_report_for_project(
    project_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> ValidationReportOut:
    try:
        report = ReportService.get_latest_for_project(db, project_id, current_user)
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Project has no completed validation report yet"
        ) from exc

    findings = ReportService.get_findings_for_job(db, report.job_id)
    return report_to_schema(report, findings)


@router.get("/validation", response_model=list[ValidationHistoryEntryOut])
def list_validation_history(
    project_id: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ValidationHistoryEntryOut]:
    """Backs `ReportService.listHistory()` / the History page — see
    BACKEND_ARCHITECTURE.md §6. Lives alongside the report endpoints
    (not validation.py) because its response shape and purpose are
    report-history, not job-progress, even though the URL is
    `/validation`."""
    jobs = ValidationJobService.list_for_owner(db, current_user, project_id=project_id, limit=limit)
    job_ids = [j.id for j in jobs]

    # Batch-load reports + deployment matrices for every listed job in two
    # queries rather than one-per-row (the previous N+1).
    reports_by_job = {
        r.job_id: r
        for r in db.query(ValidationReport).filter(ValidationReport.job_id.in_(job_ids)).all()
    } if job_ids else {}
    verdict_by_job = {
        m.job_id: m.verdict.value
        for m in db.query(ValidationMatrix).filter(ValidationMatrix.job_id.in_(job_ids)).all()
    } if job_ids else {}

    return [
        job_to_history_entry(job, reports_by_job.get(job.id), verdict_by_job.get(job.id))
        for job in jobs
    ]
