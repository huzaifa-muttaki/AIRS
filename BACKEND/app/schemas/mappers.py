"""
ORM model -> API schema conversion, kept out of both layers so neither
the SQLAlchemy models nor the Pydantic schemas need to know about the
other. This is also where the enum-to-string, datetime-to-ISO8601, and
"nullable placeholder until a later phase populates it" decisions live
— one place to look when the frontend's expected shape and the current
DB state disagree.
"""

from app.models.finding import Finding
from app.models.project import Project
from app.models.validation_job import ValidationJob
from app.models.validation_report import ValidationReport
from app.schemas.common import RecommendationOut
from app.schemas.project import ProjectOut
from app.schemas.report import (
    DependencySummaryOut,
    EngineeringSignalsOut,
    RuntimeAnalysisSummaryOut,
    StaticAnalysisSummaryOut,
    ValidationHistoryEntryOut,
    ValidationReportOut,
)
from app.schemas.validation import StageEventOut, ValidationJobOut


def project_to_schema(project: Project) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        repository=project.repository,
        language=project.language,
        framework=project.framework,
        tech_stack=project.tech_stack or [],
        lines_of_code=project.lines_of_code,
        created_at=project.created_at.isoformat(),
        latest_job_id=project.latest_job_id,
        latest_job_stage=project.latest_job_stage.value if project.latest_job_stage else None,
        latest_report_id=project.latest_report_id,
        deployment_confidence=project.deployment_confidence,
        latest_validation_status=(
            project.latest_validation_status.value if project.latest_validation_status else None
        ),
        cloud_cost_risk=project.cloud_cost_risk.value if project.cloud_cost_risk else None,
        last_validated_at=project.last_validated_at,
    )


def validation_job_to_schema(job: ValidationJob) -> ValidationJobOut:
    return ValidationJobOut(
        id=job.id,
        project_id=job.project_id,
        project_name=job.project.name,
        current_stage=job.current_stage.value,
        outcome=job.outcome.value if job.outcome else None,
        stages=[
            StageEventOut(
                stage=s.stage.value,
                status=s.status.value,
                started_at=s.started_at.isoformat() if s.started_at else None,
                completed_at=s.completed_at.isoformat() if s.completed_at else None,
                detail=s.detail,
            )
            for s in job.stages
        ],
        started_at=job.started_at.isoformat() if job.started_at else None,
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
        report_id=job.report_id,
    )


def finding_to_recommendation(finding: Finding) -> RecommendationOut:
    return RecommendationOut(
        id=finding.id,
        title=finding.title,
        description=finding.description,
        severity=finding.severity.value,
        category=finding.category.value,
        effort=finding.effort.value,
    )


def report_to_schema(report: ValidationReport, recommendations: list[Finding]) -> ValidationReportOut:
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
    latest_explanation = report.ai_explanations[-1] if report.ai_explanations else None

    return ValidationReportOut(
        id=report.id,
        project_id=report.project_id,
        job_id=report.job_id,
        generated_at=report.generated_at.isoformat(),
        lines_analyzed=report.lines_analyzed,
        cloud_cost_risk=report.cloud_cost_risk.value,
        score_delta_since_last_run=report.score_delta_since_last_run,
        signals=signals,
        static_analysis=(
            StaticAnalysisSummaryOut(**report.static_analysis_summary) if report.static_analysis_summary else None
        ),
        dependencies=(
            DependencySummaryOut(**report.dependency_summary) if report.dependency_summary else None
        ),
        runtime_analysis=(
            RuntimeAnalysisSummaryOut(**report.runtime_analysis_summary)
            if report.runtime_analysis_summary
            else None
        ),
        recommendations=[finding_to_recommendation(f) for f in recommendations],
        ai_explanation=latest_explanation.output_text if latest_explanation else None,
    )


def job_to_history_entry(job: ValidationJob, report: ValidationReport | None) -> ValidationHistoryEntryOut:
    """`report` is the ValidationReport linked to this specific job, if
    any — NOT the project's denormalized "latest" report, which could
    belong to a different, more recent job than the one being listed
    here."""
    return ValidationHistoryEntryOut(
        id=job.id,
        project_id=job.project_id,
        project_name=job.project.name,
        report_id=job.report_id,
        date=(job.completed_at or job.started_at or job.created_at).isoformat(),
        deployment_confidence=(
            report.deployment_confidence if report and report.deployment_confidence is not None else 0
        ),
        validation_status=(report.validation_status.value if report and report.validation_status else "Not Ready"),
        cloud_cost_risk=report.cloud_cost_risk.value if report else "Low",
        engine_version="AIRS Engine (unreleased)",
    )
