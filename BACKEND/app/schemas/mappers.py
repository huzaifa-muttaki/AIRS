"""
ORM model -> API schema conversion, kept out of both layers so neither
the SQLAlchemy models nor the Pydantic schemas need to know about the
other. This is also where the enum-to-string, datetime-to-ISO8601, and
"nullable placeholder until a later phase populates it" decisions live
— one place to look when the frontend's expected shape and the current
DB state disagree.
"""

from app.models.deployment_validation import ValidationCheck, ValidationMatrix
from app.models.enums import JobStatus
from app.models.finding import Finding
from app.models.project import Project
from app.models.project_component import ProjectComponent
from app.models.project_profile import ProjectProfile
from app.models.validation_job import ValidationJob
from app.models.validation_report import ValidationReport
from app.schemas.common import RecommendationOut
from app.schemas.deployment_validation import (
    ReadinessDimensionOut,
    ReadinessScoreOut,
    ValidationCheckOut,
    ValidationMatrixOut,
)
from app.schemas.project import ProjectOut
from app.schemas.project_profile import EvidenceItemOut, ProjectComponentOut, ProjectProfileOut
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
                error=s.error,
            )
            for s in job.stages
        ],
        started_at=job.started_at.isoformat() if job.started_at else None,
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
        report_id=job.report_id,
    )


_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def finding_to_recommendation(finding: Finding) -> RecommendationOut:
    return RecommendationOut(
        id=finding.id,
        title=finding.title,
        description=finding.description,
        severity=finding.severity.value,
        category=finding.category.value,
        effort=finding.effort.value,
        source=finding.source_tool,
        rule_id=finding.rule_id,
        file_path=finding.file_path,
        line_number=finding.line_number,
        column_number=finding.column_number,
        reference_url=finding.reference_url,
        raw_severity=getattr(finding, "raw_severity", None),
    )


def findings_to_ranked_recommendations(findings: list[Finding]) -> list[RecommendationOut]:
    """Worst-first ordering so the report's "Recommendations" section
    actually leads with what matters — critical/high before the long
    tail of low-severity lint. Deterministic tiebreak on category then
    title so the list is stable between identical runs."""
    ordered = sorted(
        findings,
        key=lambda f: (_SEVERITY_RANK.get(f.severity.value, 9), f.category.value, f.title),
    )
    return [finding_to_recommendation(f) for f in ordered]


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
        recommendations=findings_to_ranked_recommendations(recommendations),
        ai_explanation=latest_explanation.output_text if latest_explanation else None,
    )


_JOB_STATUS_TO_HISTORY = {
    JobStatus.CREATED: "running",
    JobStatus.RUNNING: "running",
    JobStatus.COMPLETED: "completed",
    JobStatus.FAILED: "failed",
    JobStatus.CANCELLED: "cancelled",
}


def job_to_history_entry(
    job: ValidationJob, report: ValidationReport | None, deployment_verdict: str | None = None
) -> ValidationHistoryEntryOut:
    """`report` is the ValidationReport linked to this specific job, if
    any — NOT the project's denormalized "latest" report, which could
    belong to a different, more recent job than the one being listed
    here. A run with no numeric score (Insufficient Evidence, failed
    before scoring, still running) reports null confidence/status and
    its real job_status, rather than being flattened to "Not Ready · 0%"."""
    return ValidationHistoryEntryOut(
        id=job.id,
        project_id=job.project_id,
        project_name=job.project.name,
        report_id=job.report_id,
        date=(job.completed_at or job.started_at or job.created_at).isoformat(),
        deployment_verdict=deployment_verdict,
        deployment_confidence=report.deployment_confidence if report else None,
        validation_status=(report.validation_status.value if report and report.validation_status else None),
        job_status=_JOB_STATUS_TO_HISTORY.get(job.status, "running"),
        cloud_cost_risk=report.cloud_cost_risk.value if report else "Low",
        engine_version=f"AIRS scoring {report.scoring_profile_version}" if report else "—",
    )


def project_component_to_schema(component: ProjectComponent) -> ProjectComponentOut:
    return ProjectComponentOut(
        id=component.id,
        role=component.role.value,
        root_path=component.root_path,
        primary_language=component.primary_language,
        detected_languages=component.detected_languages,
        framework=component.framework,
        project_type=component.project_type.value,
        entry_point=component.entry_point,
        dependency_manifest=component.dependency_manifest,
        test_framework=component.test_framework,
        build_system=component.build_system,
        package_manager=component.package_manager,
        start_command=component.start_command,
    )


def project_profile_to_schema(profile: ProjectProfile) -> ProjectProfileOut:
    return ProjectProfileOut(
        project_id=profile.project_id,
        primary_language=profile.primary_language,
        detected_languages=profile.detected_languages,
        framework=profile.framework,
        project_type=profile.project_type.value,
        entry_point=profile.entry_point,
        dependency_manifest=profile.dependency_manifest,
        test_framework=profile.test_framework,
        build_system=profile.build_system,
        package_manager=profile.package_manager,
        docker_detected=profile.docker_detected,
        deployment_config_detected=profile.deployment_config_detected,
        environment_variables_detected=profile.environment_variables_detected,
        detection_confidence=profile.detection_confidence.value,
        components=[project_component_to_schema(c) for c in profile.components],
        evidence=[EvidenceItemOut(**item) for item in profile.evidence],
        detector_version=profile.detector_version,
        updated_at=profile.updated_at.isoformat(),
    )


def validation_check_to_schema(check: ValidationCheck) -> ValidationCheckOut:
    return ValidationCheckOut(
        check_id=check.check_id,
        category=check.category.value,
        status=check.status.value,
        applicable=check.applicable,
        blocking=check.blocking,
        advisory=bool(getattr(check, "advisory", False)),
        summary=check.summary,
        evidence=check.evidence,
        started_at=check.started_at.isoformat(),
        completed_at=check.completed_at.isoformat(),
        duration_ms=check.duration_ms,
        component_id=check.component_id,
        component_role=check.component_role.value if check.component_role else None,
        component_language=check.component_language,
    )


def _readiness_to_schema(detail: dict | None) -> ReadinessScoreOut | None:
    if not detail:
        return None
    return ReadinessScoreOut(
        model_version=detail.get("modelVersion", "rs-1"),
        score=detail.get("score"),
        state=detail.get("state", "insufficient_evidence"),
        reason=detail.get("reason", ""),
        evidence_coverage=detail.get("evidenceCoverage", 0),
        dimensions=[
            ReadinessDimensionOut(
                key=d.get("key", ""),
                label=d.get("label", ""),
                weight=d.get("weight", 0.0),
                value=d.get("value"),
                state=d.get("state", "not_applicable"),
                detail=d.get("detail", ""),
                inputs=d.get("inputs", []),
            )
            for d in (detail.get("dimensions") or [])
        ],
    )


def validation_matrix_to_schema(matrix: ValidationMatrix) -> ValidationMatrixOut:
    return ValidationMatrixOut(
        job_id=matrix.job_id,
        project_id=matrix.project_id,
        verdict=matrix.verdict.value,
        verdict_reason=matrix.verdict_reason,
        engine_version=matrix.engine_version,
        checks=[validation_check_to_schema(c) for c in matrix.checks],
        created_at=matrix.created_at.isoformat(),
        readiness=_readiness_to_schema(getattr(matrix, "readiness_detail", None)),
    )
