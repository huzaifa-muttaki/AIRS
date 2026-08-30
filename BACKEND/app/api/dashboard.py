from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.common import TimeSeriesPointOut, TrendPointOut
from app.schemas.mappers import findings_to_ranked_recommendations, project_to_schema
from app.schemas.report import DashboardSummaryOut, EngineeringSignalsOut
from app.services.deployment_validation_service import DeploymentValidationService, ValidationMatrixNotFoundError
from app.services.project_service import ProjectService
from app.services.report_service import ReportService

# The signal fields the dashboard reports a run-over-run delta for.
_DELTA_SIGNALS = (
    "deploymentConfidence",
    "securityScore",
    "runtimeStability",
    "architectureHealth",
    "dependencyHealth",
    "maintainability",
)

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
    # The most recently validated project drives the hero — not just the
    # first one in the list that happens to have a report.
    primary_project = max(
        (p for p in projects if p.latest_report_id),
        key=lambda p: p.last_validated_at or "",
        default=None,
    )

    signals = _EMPTY_SIGNALS
    top_findings = []
    cloud_cost_risk = "Low"
    readiness_trend: list[TrendPointOut] = []
    system_time_series: list[TimeSeriesPointOut] = []
    score_deltas: dict[str, int] = {}
    verdict: str | None = None
    verdict_reason: str | None = None

    if primary_project:
        try:
            matrix = DeploymentValidationService.get_latest_for_project(db, primary_project.id, current_user)
            verdict, verdict_reason = matrix.verdict.value, matrix.verdict_reason
        except ValidationMatrixNotFoundError:
            pass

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
            top_findings = findings_to_ranked_recommendations(findings)[:3]

            # Real per-analysis load-test samples from this report — the
            # dashboard's CPU/Memory/latency charts. Empty (charts hidden)
            # when runtime monitoring didn't run for this project.
            for point in (report.runtime_analysis_summary or {}).get("time_series", []):
                system_time_series.append(
                    TimeSeriesPointOut(
                        time=point.get("time", ""),
                        cpu=point.get("cpu", 0.0),
                        memory=point.get("memory", 0.0),
                        response_time=point.get("response_time", 0.0),
                        requests=point.get("requests", 0),
                    )
                )

            # Real readiness trend from this project's own report history.
            history = ReportService.list_recent_for_project(db, primary_project.id)
            for r in history:
                readiness_trend.append(
                    TrendPointOut(
                        date=r.generated_at.isoformat(),
                        readiness=float(r.deployment_confidence) if r.deployment_confidence is not None else 0.0,
                        security=float(r.security_score) if r.security_score is not None else 0.0,
                        stability=float(r.runtime_stability) if r.runtime_stability is not None else 0.0,
                    )
                )

            if len(history) >= 2:
                prev, latest = history[-2], history[-1]
                pairs = {
                    "deploymentConfidence": (prev.deployment_confidence, latest.deployment_confidence),
                    "securityScore": (prev.security_score, latest.security_score),
                    "runtimeStability": (prev.runtime_stability, latest.runtime_stability),
                    "architectureHealth": (prev.architecture_health, latest.architecture_health),
                    "dependencyHealth": (prev.dependency_health, latest.dependency_health),
                    "maintainability": (prev.maintainability, latest.maintainability),
                }
                score_deltas = {
                    key: (new - old) for key, (old, new) in pairs.items() if old is not None and new is not None
                }

    return DashboardSummaryOut(
        primary_project_id=primary_project.id if primary_project else None,
        primary_project_verdict=verdict,
        primary_project_verdict_reason=verdict_reason,
        signals=signals,
        cloud_cost_risk=cloud_cost_risk,
        cloud_cost_note="" if cloud_cost_risk == "Low" else "Review sandbox resource allocation across projects",
        score_deltas=score_deltas,
        readiness_trend=readiness_trend,
        system_time_series=system_time_series,
        recent_projects=[project_to_schema(p) for p in projects],
        top_findings=top_findings,
    )
