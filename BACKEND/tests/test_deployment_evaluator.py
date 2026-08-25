"""
Pure unit tests for app/analysis/deployment/evaluator.py — no Docker,
no DB, no executors. Hand-built CheckResult lists in, verdict out.
These are literally the worked examples from the Phase 2 spec.
"""

from datetime import datetime, timezone

from app.analysis.deployment.contracts import CheckResult
from app.analysis.deployment.evaluator import evaluate
from app.models.enums import CheckCategory, CheckStatus, DeploymentReadinessVerdict

_NOW = datetime.now(timezone.utc)


def _check(check_id, status, applicable=True, blocking=True, category=CheckCategory.DEPENDENCIES):
    return CheckResult(
        check_id=check_id,
        category=category,
        status=status,
        applicable=applicable,
        blocking=blocking,
        summary="test",
        evidence={},
        started_at=_NOW,
        completed_at=_NOW,
        duration_ms=0,
    )


def test_all_required_checks_pass_is_ready():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("build.build", CheckStatus.PASS),
        _check("tests.execution", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.READY


def test_one_blocking_failure_is_not_ready_even_with_everything_else_passing():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("build.build", CheckStatus.PASS),
        _check("tests.execution", CheckStatus.FAIL),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.NOT_READY
    assert "tests.execution" in result.reason


def test_required_check_not_assessed_is_insufficient_evidence_not_pass():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("build.build", CheckStatus.PASS),
        _check("tests.execution", CheckStatus.NOT_ASSESSED),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.INSUFFICIENT_EVIDENCE
    assert "tests.execution" in result.reason


def test_not_applicable_docker_with_everything_else_passing_is_ready():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("docker.build", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
        _check("docker.container_startup", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
        _check("tests.execution", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.READY


def test_non_blocking_gap_is_conditionally_ready_not_ready_and_not_not_ready():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("tests.execution", CheckStatus.PASS),
        _check(
            "security.static",
            CheckStatus.FAIL,
            blocking=False,
            category=CheckCategory.SECURITY,
        ),  # a HIGH (not critical) finding: FAIL but non-blocking
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.CONDITIONALLY_READY
    assert "security.static" in result.reason


def test_non_blocking_not_assessed_is_conditionally_ready():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check(
            "configuration.environment",
            CheckStatus.NOT_ASSESSED,
            blocking=False,
            category=CheckCategory.CONFIGURATION,
        ),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.CONDITIONALLY_READY


def test_blocking_failure_takes_precedence_over_insufficient_evidence():
    """A blocking FAIL must win over a simultaneous NOT_ASSESSED on a
    different blocking check — NOT_READY, not INSUFFICIENT_EVIDENCE,
    per the evaluator's documented precedence order."""
    checks = [
        _check("dependencies.install", CheckStatus.FAIL),
        _check("build.build", CheckStatus.NOT_ASSESSED),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.NOT_READY


def test_empty_matrix_is_ready():
    """No applicable checks at all (e.g. a project AIRS could determine
    almost nothing about, but nothing it did check failed) — vacuously
    READY under the strict rules above, not a crash or a fabricated
    other state."""
    checks = [
        _check("startup.startup", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.READY


def test_confident_high_pass_rate_does_not_override_a_blocking_failure():
    """The exact scenario named in the spec: many passing checks plus
    one critical/blocking failure must NOT become READY or
    CONDITIONALLY_READY — there is no percentage anywhere in this
    module to average the failure away."""
    checks = [_check(f"dependencies.install.{i}", CheckStatus.PASS) for i in range(19)] + [
        _check("security.static", CheckStatus.FAIL, blocking=True, category=CheckCategory.SECURITY)
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.NOT_READY
