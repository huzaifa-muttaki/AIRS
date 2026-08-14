"""
Pure unit tests against directly-inserted Finding/AnalysisResult rows —
no Celery, no Docker, no k6, deterministic. SQLite's test engine doesn't
enforce foreign keys (confirmed: no PRAGMA foreign_keys=ON anywhere in
conftest.py), so these rows use a synthetic job_id with no real
ValidationJob behind it — fine for testing the aggregator's pure query
+ math logic in isolation.
"""

import pytest

from app.analysis.signals.aggregator import (
    RawSignals,
    SignalAggregator,
    apply_gates,
    dependency_coverage_status,
    static_coverage_status,
)
from app.analysis.signals.scoring_profile import ScoringProfileError, load_scoring_profile
from app.models.analysis_result import AnalysisResult
from app.models.enums import Effort, FindingCategory, PipelineStage, Severity
from app.models.finding import Finding

JOB_ID = "test-job-signal-aggregation"


def _add_finding(db, *, category, severity, effort=Effort.MEDIUM):
    db.add(Finding(job_id=JOB_ID, category=category, severity=severity, title="t", description="", effort=effort))
    db.commit()


def _add_result(db, *, stage, tool_name, status="ok", raw_output=None):
    db.add(AnalysisResult(job_id=JOB_ID, stage=stage, tool_name=tool_name, status=status, raw_output=raw_output or {}))
    db.commit()


@pytest.fixture()
def profile():
    load_scoring_profile.cache_clear()
    return load_scoring_profile()


def test_scoring_profile_loads_real_defaults(profile):
    assert profile.version == "v2"
    assert profile.deployment_confidence_weights == {
        "security_score": 0.30,
        "runtime_stability": 0.20,
        "architecture_health": 0.20,
        "dependency_health": 0.15,
        "maintainability": 0.15,
    }
    assert sum(profile.deployment_confidence_weights.values()) == pytest.approx(1.0)
    assert profile.minimum_coverage_ratio == 0.5


def test_scoring_profile_missing_file_fails_loudly(monkeypatch):
    import app.analysis.signals.scoring_profile as sp_module

    monkeypatch.setattr(sp_module.settings, "scoring_profile_path", "does/not/exist.yaml")
    load_scoring_profile.cache_clear()
    with pytest.raises(ScoringProfileError):
        load_scoring_profile()
    load_scoring_profile.cache_clear()


def test_scoring_profile_malformed_yaml_fails_loudly(tmp_path, monkeypatch):
    import app.analysis.signals.scoring_profile as sp_module

    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("version: v1\n# missing everything else\n")
    monkeypatch.setattr(sp_module.settings, "scoring_profile_path", str(bad_file))
    load_scoring_profile.cache_clear()
    with pytest.raises(ScoringProfileError):
        load_scoring_profile()
    load_scoring_profile.cache_clear()


def test_all_signals_none_when_nothing_measured(db_session, profile):
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw == RawSignals(
        security_score=None,
        dependency_health=None,
        runtime_stability=None,
        architecture_health=None,
        maintainability=None,
        resource_efficiency=None,
        technical_debt_score=None,
        critical_findings_count=0,
        human_attention_required_count=0,
        deployment_confidence_pre_gates=None,
        deployment_confidence_coverage_ratio=0.0,
    )
    confidence, status = apply_gates(
        raw.deployment_confidence_pre_gates,
        raw.critical_findings_count,
        raw.runtime_stability,
        raw.deployment_confidence_coverage_ratio,
        profile,
    )
    assert confidence is None
    assert status == "Insufficient Evidence"


def test_security_score_is_100_when_static_ran_with_no_findings(db_session, profile):
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", raw_output={"files_scanned": 1})
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.security_score == 100  # a real, earned 100 — the stage ran and found nothing


def test_signals_are_none_not_100_when_zero_files_scanned(db_session, profile):
    """The exact Askverse false-100 defect, at the unit level: a stage
    that ran but scanned 0 files (e.g. an unsupported tech stack) must
    not be treated identically to a stage that genuinely scanned real
    files and found nothing."""
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", raw_output={"files_scanned": 0})
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", raw_output={"files_scanned": 0})
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="radon", raw_output={"files_scanned": 0})
    _add_result(
        db_session,
        stage=PipelineStage.DEPENDENCY_VALIDATION,
        tool_name="osv",
        raw_output={"total_dependencies": 0, "vulnerable": 0, "skipped_reason": "no requirements.txt found"},
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.security_score is None
    assert raw.architecture_health is None
    assert raw.maintainability is None
    assert raw.technical_debt_score is None
    assert raw.dependency_health is None
    assert raw.deployment_confidence_pre_gates is None
    assert raw.deployment_confidence_coverage_ratio == 0.0


def test_signals_are_none_when_all_static_tools_failed(db_session, profile):
    """Files existed (files_scanned > 0) but every tool errored — no
    real evidence was produced either, same as zero files."""
    _add_result(
        db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", status="error", raw_output={"files_scanned": 5}
    )
    _add_result(
        db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", status="error", raw_output={"files_scanned": 5}
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.security_score is None
    assert raw.architecture_health is None
    assert raw.maintainability is None


def test_static_coverage_status_classification(db_session):
    assert static_coverage_status([]) == "not_analyzed"

    zero_file_result = AnalysisResult(
        job_id=JOB_ID, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", status="ok", raw_output={"files_scanned": 0}
    )
    assert static_coverage_status([zero_file_result]) == "no_coverage"

    all_failed_result = AnalysisResult(
        job_id=JOB_ID, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", status="error", raw_output={"files_scanned": 3}
    )
    assert static_coverage_status([all_failed_result]) == "no_coverage"

    real_result = AnalysisResult(
        job_id=JOB_ID, stage=PipelineStage.STATIC_ANALYSIS, tool_name="pylint", status="ok", raw_output={"files_scanned": 3}
    )
    assert static_coverage_status([real_result]) == "measured"


def test_dependency_coverage_status_classification(db_session):
    assert dependency_coverage_status([]) == "not_analyzed"

    zero_dep_result = AnalysisResult(
        job_id=JOB_ID, stage=PipelineStage.DEPENDENCY_VALIDATION, tool_name="osv", status="ok", raw_output={"total_dependencies": 0}
    )
    assert dependency_coverage_status([zero_dep_result]) == "no_coverage"

    real_result = AnalysisResult(
        job_id=JOB_ID, stage=PipelineStage.DEPENDENCY_VALIDATION, tool_name="osv", status="ok", raw_output={"total_dependencies": 5}
    )
    assert dependency_coverage_status([real_result]) == "measured"


def test_security_score_penalizes_security_and_dependency_findings(db_session, profile):
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", raw_output={"files_scanned": 1})
    _add_finding(db_session, category=FindingCategory.SECURITY, severity=Severity.HIGH)  # -15
    _add_finding(db_session, category=FindingCategory.DEPENDENCY, severity=Severity.CRITICAL)  # -25
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.security_score == 60


def test_architecture_health_and_maintainability_penalized_independently(db_session, profile):
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="radon", raw_output={"files_scanned": 1})
    _add_finding(db_session, category=FindingCategory.ARCHITECTURE, severity=Severity.MEDIUM)  # -7
    _add_finding(db_session, category=FindingCategory.MAINTAINABILITY, severity=Severity.LOW)  # -2
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.architecture_health == 93
    assert raw.maintainability == 98


def test_dependency_health_ratio(db_session, profile):
    _add_result(
        db_session,
        stage=PipelineStage.DEPENDENCY_VALIDATION,
        tool_name="osv",
        raw_output={"total_dependencies": 10, "vulnerable": 2},
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.dependency_health == 80


def test_dependency_health_none_when_nothing_to_assess(db_session, profile):
    _add_result(
        db_session,
        stage=PipelineStage.DEPENDENCY_VALIDATION,
        tool_name="osv",
        raw_output={"total_dependencies": 0, "vulnerable": 0},
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.dependency_health is None


def test_runtime_stability_from_k6_success_rate(db_session, profile):
    _add_result(
        db_session, stage=PipelineStage.RUNTIME_ANALYSIS, tool_name="k6", raw_output={"api_success_rate_percent": 95.4}
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.runtime_stability == 95


def test_runtime_stability_capped_by_crash_finding(db_session, profile):
    _add_result(
        db_session, stage=PipelineStage.RUNTIME_ANALYSIS, tool_name="k6", raw_output={"api_success_rate_percent": 95.0}
    )
    _add_finding(db_session, category=FindingCategory.RUNTIME, severity=Severity.CRITICAL, effort=Effort.LARGE)
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.runtime_stability == profile.runtime_crash_cap == 30


def test_resource_efficiency_from_peak_usage(db_session, profile):
    _add_result(
        db_session,
        stage=PipelineStage.RUNTIME_ANALYSIS,
        tool_name="resource_sampler",
        raw_output={"cpu_usage_percent": 40.0, "memory_usage_percent": 60.0},
    )
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.resource_efficiency == 40  # 100 - max(40, 60)


def test_technical_debt_score_combines_maintainability_and_architecture(db_session, profile):
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="radon", raw_output={"files_scanned": 2})
    _add_finding(db_session, category=FindingCategory.ARCHITECTURE, severity=Severity.LOW)  # architecture_health=98
    _add_finding(db_session, category=FindingCategory.MAINTAINABILITY, severity=Severity.LOW)  # maintainability=98
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    # base=(98+98)/2=98; density=2 findings/2 files=1.0; penalty=min(20, 1.0*10)=10
    assert raw.technical_debt_score == 88


def test_technical_debt_score_none_without_both_inputs(db_session, profile):
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.technical_debt_score is None


def test_critical_findings_count_is_unqualified_by_category(db_session, profile):
    _add_finding(db_session, category=FindingCategory.DEPENDENCY, severity=Severity.CRITICAL)
    _add_finding(db_session, category=FindingCategory.RUNTIME, severity=Severity.CRITICAL)
    _add_finding(db_session, category=FindingCategory.SECURITY, severity=Severity.HIGH)
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.critical_findings_count == 2


def test_human_attention_required_counts_severity_or_effort(db_session, profile):
    _add_finding(db_session, category=FindingCategory.SECURITY, severity=Severity.HIGH, effort=Effort.SMALL)
    _add_finding(db_session, category=FindingCategory.MAINTAINABILITY, severity=Severity.LOW, effort=Effort.LARGE)
    _add_finding(db_session, category=FindingCategory.MAINTAINABILITY, severity=Severity.LOW, effort=Effort.SMALL)
    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.human_attention_required_count == 2  # the HIGH one, and the LARGE-effort one — not the plain LOW/SMALL


def test_deployment_confidence_renormalizes_over_present_inputs_only(db_session, profile):
    # Only security_score (weight 0.30) and maintainability (weight 0.15) end up present.
    _add_result(db_session, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", raw_output={"files_scanned": 1})
    _add_finding(db_session, category=FindingCategory.SECURITY, severity=Severity.HIGH)  # security_score = 85
    _add_finding(db_session, category=FindingCategory.MAINTAINABILITY, severity=Severity.CRITICAL)  # maintainability = 75

    raw = SignalAggregator().compute(db_session, JOB_ID, profile)
    assert raw.security_score == 85
    assert raw.maintainability == 75
    assert raw.dependency_health is None
    assert raw.runtime_stability is None
    assert raw.architecture_health == 100  # static ran, zero ARCHITECTURE findings -> earned 100

    w_sec, w_arch, w_main = (
        profile.deployment_confidence_weights["security_score"],
        profile.deployment_confidence_weights["architecture_health"],
        profile.deployment_confidence_weights["maintainability"],
    )
    expected = round((85 * w_sec + 100 * w_arch + 75 * w_main) / (w_sec + w_arch + w_main))
    assert raw.deployment_confidence_pre_gates == expected


def test_apply_gates_critical_finding_caps_confidence(profile):
    confidence, status = apply_gates(90, critical_findings_count=1, runtime_stability=100, coverage_ratio=1.0, profile=profile)
    assert confidence == profile.critical_findings_cap == 40
    assert status == "Not Ready"  # 40 < needs_improvement threshold (50)


def test_apply_gates_low_runtime_stability_caps_confidence(profile):
    confidence, status = apply_gates(90, critical_findings_count=0, runtime_stability=20, coverage_ratio=1.0, profile=profile)
    assert confidence == profile.runtime_stability_floor_cap == 50
    assert status == "Needs Improvement"


def test_apply_gates_insufficient_evidence_below_coverage_threshold(profile):
    """A single measured signal (e.g. security_score alone, weight 0.30)
    is below the 0.5 minimum — must never reach Production Ready no
    matter how high that one signal is."""
    confidence, status = apply_gates(100, critical_findings_count=0, runtime_stability=None, coverage_ratio=0.30, profile=profile)
    assert confidence is None
    assert status == "Insufficient Evidence"


def test_apply_gates_askverse_zero_coverage_is_insufficient_evidence(profile):
    confidence, status = apply_gates(None, critical_findings_count=0, runtime_stability=None, coverage_ratio=0.0, profile=profile)
    assert confidence is None
    assert status == "Insufficient Evidence"


def test_apply_gates_proceeds_normally_at_exactly_the_threshold(profile):
    """coverage_ratio == minimum_coverage_ratio (not just above) must
    still be allowed through to the normal gates."""
    confidence, status = apply_gates(95, critical_findings_count=0, runtime_stability=100, coverage_ratio=0.5, profile=profile)
    assert confidence == 95
    assert status == "Production Ready"


@pytest.mark.parametrize(
    "confidence,critical_count,expected_status,expected_confidence",
    [
        (95, 0, "Production Ready", 95),
        # Any critical finding hard-caps confidence to critical_findings_cap (40) per §12 — which
        # itself falls below the "Needs Improvement" threshold (50), so this also becomes "Not Ready".
        (95, 1, "Not Ready", 40),
        (80, 0, "Ready for Staging", 80),
        (60, 0, "Needs Improvement", 60),
        (30, 0, "Not Ready", 30),
    ],
)
def test_validation_status_thresholds(profile, confidence, critical_count, expected_status, expected_confidence):
    result_confidence, status = apply_gates(confidence, critical_count, runtime_stability=100, coverage_ratio=1.0, profile=profile)
    assert status == expected_status
    assert result_confidence == expected_confidence
