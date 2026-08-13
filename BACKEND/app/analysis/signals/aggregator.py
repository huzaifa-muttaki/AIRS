"""
SignalAggregator — BACKEND_ARCHITECTURE.md §11-§12. Computes the 9
raw, pre-gate `EngineeringSignals` from `Finding`/`AnalysisResult` rows
earlier stages already persisted. `apply_gates` is the separate, pure
second step (`deployment_assessment_task`) that finalizes
`deployment_confidence` and derives `validation_status` — split to
match the pipeline's own two stages (SIGNAL_AGGREGATION,
DEPLOYMENT_ASSESSMENT), see the approved Phase 7 plan's §C.

Every formula below beyond `deployment_confidence`/`validation_status`
(which §12 specifies exactly) is this phase's own proposal for signals
§12 specifies only by data source — see the plan's §H. Nothing here
fabricates a value for a signal nothing was measured for: a signal is
`None` only when the stage that would produce it never ran at all
(no `AnalysisResult` row) — a stage that ran and found nothing is a
real, earned 100, not "unmeasured."
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.analysis.signals.scoring_profile import ScoringProfile
from app.models.analysis_result import AnalysisResult
from app.models.enums import FindingCategory, PipelineStage
from app.models.finding import Finding


@dataclass
class RawSignals:
    security_score: int | None
    dependency_health: int | None
    runtime_stability: int | None
    architecture_health: int | None
    maintainability: int | None
    resource_efficiency: int | None
    technical_debt_score: int | None
    critical_findings_count: int
    human_attention_required_count: int
    deployment_confidence_pre_gates: int | None


def _stage_results(db: Session, job_id: str, stage: PipelineStage) -> list[AnalysisResult]:
    return db.query(AnalysisResult).filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == stage).all()


def _penalty_score(findings: list[Finding], profile: ScoringProfile) -> int:
    penalty = sum(profile.severity_penalty.get(f.severity.value, 0) for f in findings)
    return max(0, 100 - min(100, penalty))


class SignalAggregator:
    def compute(self, db: Session, job_id: str, profile: ScoringProfile) -> RawSignals:
        all_findings = db.query(Finding).filter(Finding.job_id == job_id).all()
        by_category: dict[FindingCategory, list[Finding]] = {}
        for f in all_findings:
            by_category.setdefault(f.category, []).append(f)

        static_results = _stage_results(db, job_id, PipelineStage.STATIC_ANALYSIS)
        static_ran = bool(static_results)
        dependency_results = _stage_results(db, job_id, PipelineStage.DEPENDENCY_VALIDATION)
        runtime_results = _stage_results(db, job_id, PipelineStage.RUNTIME_ANALYSIS)

        security_score = self._security_score(static_ran, bool(dependency_results), by_category, profile)
        architecture_health = (
            _penalty_score(by_category.get(FindingCategory.ARCHITECTURE, []), profile) if static_ran else None
        )
        maintainability = (
            _penalty_score(by_category.get(FindingCategory.MAINTAINABILITY, []), profile) if static_ran else None
        )
        dependency_health = self._dependency_health(dependency_results)
        runtime_stability = self._runtime_stability(runtime_results, by_category, profile)
        resource_efficiency = self._resource_efficiency(runtime_results)

        files_scanned = 0
        if static_results:
            files_scanned = next(
                (r.raw_output.get("files_scanned", 0) for r in static_results if r.raw_output and "files_scanned" in r.raw_output),
                0,
            )
        technical_debt_score = self._technical_debt_score(
            maintainability, architecture_health, len(all_findings), files_scanned, profile
        )

        critical_findings_count = sum(1 for f in all_findings if f.severity.value in ("critical",))
        human_attention_required_count = sum(
            1
            for f in all_findings
            if f.severity.value in profile.human_attention_required_severities
            or f.effort.value in profile.human_attention_required_efforts
        )

        deployment_confidence_pre_gates = self._weighted_confidence(
            security_score, runtime_stability, architecture_health, dependency_health, maintainability, profile
        )

        return RawSignals(
            security_score=security_score,
            dependency_health=dependency_health,
            runtime_stability=runtime_stability,
            architecture_health=architecture_health,
            maintainability=maintainability,
            resource_efficiency=resource_efficiency,
            technical_debt_score=technical_debt_score,
            critical_findings_count=critical_findings_count,
            human_attention_required_count=human_attention_required_count,
            deployment_confidence_pre_gates=deployment_confidence_pre_gates,
        )

    def _security_score(
        self,
        static_ran: bool,
        dependency_ran: bool,
        by_category: dict[FindingCategory, list[Finding]],
        profile: ScoringProfile,
    ) -> int | None:
        if not static_ran and not dependency_ran:
            return None
        findings = by_category.get(FindingCategory.SECURITY, []) + by_category.get(FindingCategory.DEPENDENCY, [])
        return _penalty_score(findings, profile)

    def _dependency_health(self, dependency_results: list[AnalysisResult]) -> int | None:
        if not dependency_results:
            return None
        raw = dependency_results[0].raw_output or {}
        total = raw.get("total_dependencies", 0)
        if total <= 0:
            return None  # nothing to assess, not a fabricated "clean" 100
        vulnerable = raw.get("vulnerable", 0)
        return max(0, round(100 - (vulnerable / total) * 100))

    def _runtime_stability(
        self, runtime_results: list[AnalysisResult], by_category: dict[FindingCategory, list[Finding]], profile: ScoringProfile
    ) -> int | None:
        k6_result = next((r for r in runtime_results if r.tool_name == "k6"), None)
        if k6_result is None or k6_result.status != "ok":
            return None
        raw = k6_result.raw_output or {}
        success_rate = raw.get("api_success_rate_percent")
        if success_rate is None:
            return None
        stability = round(success_rate)
        if by_category.get(FindingCategory.RUNTIME):
            stability = min(stability, profile.runtime_crash_cap)
        return max(0, min(100, stability))

    def _resource_efficiency(self, runtime_results: list[AnalysisResult]) -> int | None:
        sampler_result = next((r for r in runtime_results if r.tool_name == "resource_sampler"), None)
        if sampler_result is None or sampler_result.status != "ok":
            return None
        raw = sampler_result.raw_output or {}
        cpu = raw.get("cpu_usage_percent")
        memory = raw.get("memory_usage_percent")
        if cpu is None or memory is None:
            return None
        return max(0, round(100 - max(cpu, memory)))

    def _technical_debt_score(
        self,
        maintainability: int | None,
        architecture_health: int | None,
        total_findings: int,
        files_scanned: int,
        profile: ScoringProfile,
    ) -> int | None:
        """§12: "derived from maintainability + architecture + finding
        density over time." True historical trending (the "over time"
        part) is not built here — there's no second report to trend
        against on a project's first run; this is the current-report-only
        rollup, deliberately not a full implementation of that phrase."""
        if maintainability is None or architecture_health is None:
            return None
        base = (maintainability + architecture_health) / 2
        density = total_findings / max(files_scanned, 1)
        penalty = min(profile.technical_debt_density_penalty_cap, density * profile.technical_debt_density_penalty_multiplier)
        return max(0, round(base - penalty))

    def _weighted_confidence(
        self,
        security_score: int | None,
        runtime_stability: int | None,
        architecture_health: int | None,
        dependency_health: int | None,
        maintainability: int | None,
        profile: ScoringProfile,
    ) -> int | None:
        inputs = {
            "security_score": security_score,
            "runtime_stability": runtime_stability,
            "architecture_health": architecture_health,
            "dependency_health": dependency_health,
            "maintainability": maintainability,
        }
        present = {k: v for k, v in inputs.items() if v is not None}
        if not present:
            return None
        weights = profile.deployment_confidence_weights
        total_weight = sum(weights[k] for k in present)
        if total_weight <= 0:
            return None
        weighted_sum = sum(present[k] * weights[k] for k in present)
        return round(weighted_sum / total_weight)


def apply_gates(
    deployment_confidence_pre_gates: int | None,
    critical_findings_count: int,
    runtime_stability: int | None,
    profile: ScoringProfile,
) -> tuple[int | None, str | None]:
    """BACKEND_ARCHITECTURE.md §12's exact hard-gate + threshold logic.
    Returns (deployment_confidence, validation_status) — both None if
    nothing was ever computed to gate in the first place."""
    if deployment_confidence_pre_gates is None:
        return None, None

    confidence = deployment_confidence_pre_gates
    if critical_findings_count > 0:
        confidence = min(confidence, profile.critical_findings_cap)
    if runtime_stability is not None and runtime_stability < profile.runtime_stability_floor_threshold:
        confidence = min(confidence, profile.runtime_stability_floor_cap)

    thresholds = profile.validation_status_thresholds
    if confidence >= thresholds["production_ready"] and critical_findings_count == 0:
        status = "Production Ready"
    elif confidence >= thresholds["ready_for_staging"]:
        status = "Ready for Staging"
    elif confidence >= thresholds["needs_improvement"]:
        status = "Needs Improvement"
    else:
        status = "Not Ready"

    return confidence, status
