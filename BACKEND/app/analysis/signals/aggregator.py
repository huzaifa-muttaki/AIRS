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
`None` unless the stage that would produce it both ran AND produced
real coverage (`static_coverage_status`/`dependency_coverage_status`
below) — "an `AnalysisResult` row exists" is NOT the same claim as
"this was actually analyzed," a distinction this file got wrong for
security/architecture/maintainability until the Askverse false-100
defect (a real project with 0 files scanned, 0 dependencies, and no
Dockerfile scored 100/Production Ready) proved it. `dependency_health`
already made this distinction correctly from Phase 7 on; the fix
brings the other three signals in line with that existing pattern.
"""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.analysis.signals.scoring_profile import ScoringProfile
from app.models.analysis_result import AnalysisResult
from app.models.enums import FindingCategory, PipelineStage
from app.models.finding import Finding

CoverageStatus = Literal["measured", "no_coverage", "not_analyzed"]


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
    # Share (0.0-1.0) of deployment_confidence's total weight backed by
    # genuinely-measured signals — apply_gates' minimum-coverage gate
    # reads this to decide whether a numeric verdict is allowed at all.
    deployment_confidence_coverage_ratio: float


def _stage_results(db: Session, job_id: str, stage: PipelineStage) -> list[AnalysisResult]:
    return db.query(AnalysisResult).filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == stage).all()


def _penalty_score(findings: list[Finding], profile: ScoringProfile) -> int:
    penalty = sum(profile.severity_penalty.get(f.severity.value, 0) for f in findings)
    return max(0, 100 - min(100, penalty))


def _static_summary_rows(static_results: list[AnalysisResult]) -> list[AnalysisResult]:
    return [r for r in static_results if r.tool_name == "static-analysis"]




def static_files_scanned(static_results: list[AnalysisResult]) -> int:
    """Total source files static analysis actually looked at, summed
    across every genuinely-analyzed language (an unsupported / n-a /
    insufficient language contributes 0, not its recognized-file count)."""
    summary_rows = _static_summary_rows(static_results)
    if summary_rows:
        return sum(
            int((r.raw_output or {}).get("files_scanned", 0))
            for r in summary_rows
            if (r.raw_output or {}).get("outcome") in ("analyzed", "partial")
        )
    return next(
        (r.raw_output.get("files_scanned", 0) for r in static_results if r.raw_output and "files_scanned" in r.raw_output),
        0,
    )


# The weighted Software Readiness Score's numeric signals (security /
# architecture / maintainability) are calibrated for the Python tool set
# — pylint, bandit, radon. Multi-language static analysis produces real
# findings and evidence for JS/TS (see the report's per-language
# `languages` breakdown and static_analysis_report_coverage), but must
# NOT feed a fabricated 100 into a signal slot no analyzer actually
# measured for that language. So the scoring gate stays keyed on the
# tools that genuinely populate those signals. JS/TS -> numeric-signal
# calibration is a deliberate future step.
_SCORING_STATIC_TOOLS = {"pylint", "bandit", "radon"}


def static_coverage_status(static_results: list[AnalysisResult]) -> CoverageStatus:
    """The SCORING gate. "not_analyzed": the stage never ran. "measured":
    at least one Python analyzer (pylint/bandit/radon) ran OK over real
    files. "no_coverage": everything else (JS/TS-only project, unsupported
    stack, or every scoring analyzer unavailable/errored)."""
    if not static_results:
        return "not_analyzed"
    for r in static_results:
        if r.tool_name not in _SCORING_STATIC_TOOLS or r.status != "ok":
            continue
        if int((r.raw_output or {}).get("files_scanned", 0)) > 0:
            return "measured"
    return "no_coverage"


def static_analysis_report_coverage(static_results: list[AnalysisResult]) -> str:
    """The DISPLAY coverage — reflects every language, not just the
    Python-scored ones. "measured"/"partial" when a language was
    genuinely analyzed; "unsupported" when the only thing found was a
    stack AIRS has no analyzer for; "no_coverage" otherwise."""
    summary_rows = _static_summary_rows(static_results)
    if not summary_rows:
        # Legacy shape.
        return static_coverage_status(static_results) if static_results else "no_coverage"
    outcomes = {(r.raw_output or {}).get("outcome") for r in summary_rows}
    if "analyzed" in outcomes:
        return "measured"
    if "partial" in outcomes:
        return "partial"
    if outcomes == {"unsupported"}:
        return "unsupported"
    return "no_coverage"


def dependency_coverage_status(dependency_results: list[AnalysisResult]) -> CoverageStatus:
    """"measured" only when a vulnerability scan genuinely ran over >=1
    resolved dependency for some ecosystem. A scanner that was unavailable
    / found nothing to resolve / a project with no deps -> "no_coverage",
    never "measured" and never a fabricated PASS."""
    if not dependency_results:
        return "not_analyzed"
    eco_rows = [r for r in dependency_results if r.tool_name == "dependency-scan"]
    if eco_rows:
        for r in eco_rows:
            raw = r.raw_output or {}
            if raw.get("outcome") == "analyzed" and int(raw.get("package_count", 0)) > 0:
                return "measured"
        return "no_coverage"
    # Legacy shape (pre-Milestone-2 rows).
    raw = dependency_results[0].raw_output or {}
    total = raw.get("total_dependencies", 0)
    if total > 0 and any(r.status == "ok" for r in dependency_results):
        return "measured"
    return "no_coverage"


class SignalAggregator:
    def compute(self, db: Session, job_id: str, profile: ScoringProfile) -> RawSignals:
        all_findings = db.query(Finding).filter(Finding.job_id == job_id).all()
        by_category: dict[FindingCategory, list[Finding]] = {}
        for f in all_findings:
            by_category.setdefault(f.category, []).append(f)

        static_results = _stage_results(db, job_id, PipelineStage.STATIC_ANALYSIS)
        dependency_results = _stage_results(db, job_id, PipelineStage.DEPENDENCY_VALIDATION)
        runtime_results = _stage_results(db, job_id, PipelineStage.RUNTIME_ANALYSIS)

        static_has_coverage = static_coverage_status(static_results) == "measured"
        dependency_has_coverage = dependency_coverage_status(dependency_results) == "measured"

        security_score = self._security_score(static_has_coverage, dependency_has_coverage, by_category, profile)
        architecture_health = (
            _penalty_score(by_category.get(FindingCategory.ARCHITECTURE, []), profile) if static_has_coverage else None
        )
        maintainability = (
            _penalty_score(by_category.get(FindingCategory.MAINTAINABILITY, []), profile) if static_has_coverage else None
        )
        dependency_health = self._dependency_health(dependency_results)
        runtime_stability = self._runtime_stability(runtime_results, by_category, profile)
        resource_efficiency = self._resource_efficiency(runtime_results)

        files_scanned = static_files_scanned(static_results) if static_results else 0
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

        deployment_confidence_pre_gates, coverage_ratio = self._weighted_confidence(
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
            deployment_confidence_coverage_ratio=coverage_ratio,
        )

    def _security_score(
        self,
        static_has_coverage: bool,
        dependency_has_coverage: bool,
        by_category: dict[FindingCategory, list[Finding]],
        profile: ScoringProfile,
    ) -> int | None:
        if not static_has_coverage and not dependency_has_coverage:
            return None
        findings = by_category.get(FindingCategory.SECURITY, []) + by_category.get(FindingCategory.DEPENDENCY, [])
        return _penalty_score(findings, profile)

    def _dependency_health(self, dependency_results: list[AnalysisResult]) -> int | None:
        if not dependency_results:
            return None
        eco_rows = [r for r in dependency_results if r.tool_name == "dependency-scan"]
        rows = eco_rows or dependency_results  # legacy fallback
        total = 0
        vulnerable = 0
        for r in rows:
            raw = r.raw_output or {}
            if eco_rows and raw.get("outcome") != "analyzed":
                continue
            total += int(raw.get("total_dependencies", raw.get("package_count", 0)))
            vulnerable += int(raw.get("vulnerable", 0))
        if total <= 0:
            return None  # nothing genuinely scanned — not a fabricated "clean" 100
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
    ) -> tuple[int | None, float]:
        """Returns (confidence, coverage_ratio). coverage_ratio is the
        share of total weight backed by non-None inputs — apply_gates
        uses it to decide whether a numeric verdict is allowed at all,
        independent of how high the present inputs happen to be."""
        inputs = {
            "security_score": security_score,
            "runtime_stability": runtime_stability,
            "architecture_health": architecture_health,
            "dependency_health": dependency_health,
            "maintainability": maintainability,
        }
        present = {k: v for k, v in inputs.items() if v is not None}
        weights = profile.deployment_confidence_weights
        total_weight = sum(weights[k] for k in present)
        if not present or total_weight <= 0:
            return None, 0.0
        weighted_sum = sum(present[k] * weights[k] for k in present)
        return round(weighted_sum / total_weight), total_weight


def apply_gates(
    deployment_confidence_pre_gates: int | None,
    critical_findings_count: int,
    runtime_stability: int | None,
    coverage_ratio: float,
    profile: ScoringProfile,
) -> tuple[int | None, str | None]:
    """BACKEND_ARCHITECTURE.md §12's hard-gate + threshold logic, plus
    the minimum-coverage gate added to close the Askverse false-100
    defect: evaluated FIRST, before the pre-existing gates, because a
    verdict computed from too little real evidence should never reach
    them at all. Returns (deployment_confidence, validation_status) —
    both None only when nothing was ever computed AND coverage was
    already sufficient (shouldn't happen in practice: coverage_ratio is
    0.0 exactly when deployment_confidence_pre_gates is None), kept as
    a defensive fallback rather than assumed impossible."""
    if coverage_ratio < profile.minimum_coverage_ratio:
        return None, "Insufficient Evidence"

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
