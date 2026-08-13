from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.mappers import finding_to_recommendation, project_to_schema
from app.schemas.report import DashboardSummaryOut, EngineeringSignalsOut
from app.services.project_service import ProjectService
from app.services.report_service import ReportService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

_EMPTY_SIGNALS = EngineeringSignalsOut(
    deployment_confidence=None,
    validation_status=None,
    runtime_stability=None,
    architecture_health=None,
    dependency_health=None,
    security_score=None,
    maintainability=None,
    resource_efficiency=None,
    technical_debt_score=None,
    critical_findings_count=0,
    human_attention_required_count=0,
)


@router.get("/summary", response_model=DashboardSummaryOut)
def get_dashboard_summary(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> DashboardSummaryOut:
    """Server-side composition, per the suggestion already recorded in
    the frontend's own `useDashboardSummary.ts` and formalized in
    BACKEND_ARCHITECTURE.md §6/§16. Mirrors that hook's fallback
    behavior: if no project has a completed report yet, signals come
    back as nulls/zeros rather than fabricated numbers — same shape the
    frontend mock already returns in that case.
    """
    projects = ProjectService.list_for_owner(db, current_user)
    primary_project = next((p for p in projects if p.latest_report_id), None)

    signals = _EMPTY_SIGNALS
    top_findings = []
    cloud_cost_risk = "Low"

    if primary_project and primary_project.latest_report_id:
        report = ReportService.get_by_job_id(db, primary_project.latest_job_id) if primary_project.latest_job_id else None
        if report:
            signals = EngineeringSignalsOut(
                deployment_confidence=report.deployment_confidence,
                validation_status=report.validation_status.value if report.validation_status else None,
                runtime_stability=report.runtime_stability,
                architecture_health=report.architecture_health,
                dependency_health=report.dependency_health,
                security_score=report.security_score,
                maintainability=report.maintainability,
                resource_efficiency=report.resource_efficiency,
                technical_debt_score=report.technical_debt_score,
                critical_findings_count=report.critical_findings_count,
                human_attention_required_count=report.human_attention_required_count,
            )
            cloud_cost_risk = report.cloud_cost_risk.value
            findings = ReportService.get_findings_for_job(db, report.job_id)
            top_findings = [finding_to_recommendation(f) for f in findings[:3]]

    return DashboardSummaryOut(
        primary_project_id=primary_project.id if primary_project else None,
        signals=signals,
        cloud_cost_risk=cloud_cost_risk,
        cloud_cost_note="" if cloud_cost_risk == "Low" else "Review sandbox resource allocation across projects",
        score_deltas={},
        readiness_trend=[],
        system_time_series=[],
        recent_projects=[project_to_schema(p) for p in projects],
        top_findings=top_findings,
    )
