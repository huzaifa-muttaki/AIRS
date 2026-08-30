"""
Mirrors `src/types/report.ts`. Signal fields are typed `int | None` here
(the frontend's `EngineeringSignals` type has them as always-non-null
numbers) because Phase 2 has no Signal Aggregation Engine to guarantee a
value exists yet — see app/models/validation_report.py. Once that engine
exists (a later phase), every report actually reachable via the API will
have all fields populated, matching the frontend's stricter expectation;
nothing about this schema needs to change when that happens.
"""

from typing import Literal

from app.schemas.base import CamelModel
from app.schemas.common import (
    RecommendationOut,
    RiskLevel,
    TimeSeriesPointOut,
    TrendPointOut,
    ValidationVerdict,
)
from app.schemas.project import ProjectOut

# "not_analyzed" means the whole summary is `null` instead (the stage
# never ran at all), so it never appears as a value inside a summary.
CoverageStatus = Literal["measured", "no_coverage"]
# Static analysis carries richer per-language evidence states.
StaticCoverageStatus = Literal["measured", "partial", "no_coverage", "unsupported"]
StaticAnalysisOutcomeOut = Literal[
    "analyzed", "partial", "not_applicable", "insufficient_evidence", "unsupported"
]


class StaticAnalysisToolOut(CamelModel):
    name: str
    status: str  # "ok" | "error" | "unavailable" | "not_applicable"
    config_label: str | None = None
    finding_count: int = 0
    error: str | None = None


class StaticAnalysisLanguageOut(CamelModel):
    language: str | None
    outcome: StaticAnalysisOutcomeOut
    coverage: StaticCoverageStatus
    files_analyzed: int
    lines_analyzed: int
    tools: list[StaticAnalysisToolOut] = []


class EngineeringSignalsOut(CamelModel):
    deployment_confidence: int | None
    validation_status: ValidationVerdict | None
    runtime_stability: int | None
    architecture_health: int | None
    dependency_health: int | None
    security_score: int | None
    maintainability: int | None
    resource_efficiency: int | None
    technical_debt_score: int | None
    critical_findings_count: int
    human_attention_required_count: int


class StaticAnalysisSummaryOut(CamelModel):
    files_scanned: int
    critical_findings: int
    high_findings: int
    medium_findings: int
    low_findings: int
    coverage: StaticCoverageStatus
    # One entry per analyzed language (Python / JavaScript / TypeScript /
    # …). Empty for a legacy report predating multi-language analysis.
    languages: list[StaticAnalysisLanguageOut] = []


DependencyOutcome = Literal[
    "analyzed", "no_dependencies", "not_detected", "unavailable", "error", "insufficient_evidence"
]


class DependencyEcosystemOut(CamelModel):
    ecosystem: str | None
    outcome: DependencyOutcome
    scanner: str
    scanner_status: str
    source_file: str | None
    lockfile_used: bool
    package_count: int
    vulnerable: int
    severity_counts: dict
    detail: str
    component_role: str | None = None
    component_language: str | None = None


class DependencySummaryOut(CamelModel):
    total_dependencies: int
    outdated: int
    vulnerable: int
    unmaintained: int
    coverage: CoverageStatus
    ecosystems: list[DependencyEcosystemOut] = []


class RuntimeAnalysisSummaryOut(CamelModel):
    cpu_usage_percent: float
    memory_usage_percent: float
    p95_response_time_ms: float
    api_success_rate_percent: float
    error_rate_percent: float
    time_series: list[TimeSeriesPointOut]


class ValidationReportOut(CamelModel):
    id: str
    project_id: str
    job_id: str
    generated_at: str
    lines_analyzed: int
    cloud_cost_risk: RiskLevel
    score_delta_since_last_run: int

    signals: EngineeringSignalsOut
    static_analysis: StaticAnalysisSummaryOut | None
    dependencies: DependencySummaryOut | None
    runtime_analysis: RuntimeAnalysisSummaryOut | None

    recommendations: list[RecommendationOut]
    ai_explanation: str | None


class DashboardSummaryOut(CamelModel):
    primary_project_id: str | None
    # The evidence-based Deployment Readiness verdict for the primary
    # project's latest run — "ready" | "conditionally_ready" | "not_ready"
    # | "insufficient_evidence" | None (no matrix yet). The Software
    # Readiness Score in `signals` is the complementary heuristic.
    primary_project_verdict: str | None = None
    primary_project_verdict_reason: str | None = None
    signals: EngineeringSignalsOut
    cloud_cost_risk: RiskLevel
    cloud_cost_note: str
    score_deltas: dict[str, int]
    readiness_trend: list[TrendPointOut]
    system_time_series: list[TimeSeriesPointOut]
    recent_projects: list[ProjectOut]
    top_findings: list[RecommendationOut]


class ValidationHistoryEntryOut(CamelModel):
    id: str
    project_id: str
    project_name: str
    report_id: str | None
    date: str
    # The evidence-based Deployment Validation verdict for this run —
    # "ready" | "conditionally_ready" | "not_ready" | "insufficient_evidence"
    # | None (no matrix). This is the headline; the weighted score below
    # is complementary.
    deployment_verdict: str | None
    # Null, not 0/"Not Ready", when the run produced no numeric score —
    # a run that ended in "Insufficient Evidence", failed before scoring,
    # or is still in progress must not be misrepresented as a hard fail.
    deployment_confidence: int | None
    validation_status: ValidationVerdict | None
    job_status: Literal["running", "completed", "failed", "cancelled"]
    cloud_cost_risk: RiskLevel
    engine_version: str
