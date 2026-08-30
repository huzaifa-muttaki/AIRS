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


def _check(check_id, status, applicable=True, blocking=True, category=CheckCategory.DEPENDENCIES, advisory=False):
    return CheckResult(
        check_id=check_id,
        category=category,
        status=status,
        applicable=applicable,
        blocking=blocking and not advisory,
        summary="test",
        evidence={},
        started_at=_NOW,
        completed_at=_NOW,
        duration_ms=0,
        advisory=advisory,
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


def test_non_blocking_non_advisory_not_assessed_is_conditionally_ready():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check(
            "security.static",
            CheckStatus.NOT_ASSESSED,
            blocking=False,
            category=CheckCategory.SECURITY,
        ),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.CONDITIONALLY_READY


# ---- C-4: advisory checks are shown but never move the verdict ----


def test_advisory_not_assessed_does_not_downgrade_ready():
    """A .env.example makes configuration.environment NOT_ASSESSED, but
    as an advisory check it must not block READY."""
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
        _check(
            "configuration.environment",
            CheckStatus.NOT_ASSESSED,
            category=CheckCategory.CONFIGURATION,
            advisory=True,
        ),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.READY


def test_advisory_check_never_blocks_even_on_fail():
    checks = [
        _check("dependencies.install", CheckStatus.PASS),
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
        _check("configuration.environment", CheckStatus.FAIL, category=CheckCategory.CONFIGURATION, advisory=True),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.READY


def test_advisory_does_not_hide_a_real_blocking_failure():
    checks = [
        _check("build.build", CheckStatus.FAIL),
        _check("configuration.environment", CheckStatus.NOT_ASSESSED, category=CheckCategory.CONFIGURATION, advisory=True),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.NOT_READY
    assert "build.build" in result.reason


def test_advisory_does_not_hide_a_blocking_not_assessed():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.NOT_ASSESSED),  # blocking
        _check("configuration.environment", CheckStatus.NOT_ASSESSED, category=CheckCategory.CONFIGURATION, advisory=True),
    ]
    result = evaluate(checks)
    assert result.verdict == DeploymentReadinessVerdict.INSUFFICIENT_EVIDENCE
    assert "startup.startup" in result.reason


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


# ---- M5 Part 4: verdict integrity under adversarial combinations ----


def test_m5_build_pass_runtime_fail_is_not_ready():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.FAIL),  # blocking
        _check("health.health_check", CheckStatus.NOT_ASSESSED),
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.NOT_READY


def test_m5_build_fail_runtime_unavailable_is_not_ready_blocking_wins():
    checks = [
        _check("build.build", CheckStatus.FAIL),
        _check("startup.startup", CheckStatus.NOT_ASSESSED),
    ]
    r = evaluate(checks)
    assert r.verdict == DeploymentReadinessVerdict.NOT_READY
    assert "build.build" in r.reason  # not silently INSUFFICIENT


def test_m5_build_pass_security_unavailable_advisory_is_ready():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
        _check("security.static", CheckStatus.NOT_ASSESSED, category=CheckCategory.SECURITY,
               blocking=False, advisory=True),  # no analyzer for the stack -> advisory
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.READY


def test_m5_dependency_scanner_unavailable_advisory_never_downgrades():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("dependencies.install", CheckStatus.PASS),
        _check("dependencies.vulnerabilities", CheckStatus.NOT_ASSESSED, blocking=False, advisory=True),
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.READY


def test_m5_docker_build_pass_container_startup_fail_is_not_ready():
    checks = [
        _check("docker.build", CheckStatus.PASS, category=CheckCategory.CONTAINER_DOCKER),
        _check("docker.container_startup", CheckStatus.FAIL, category=CheckCategory.CONTAINER_DOCKER),
        _check("startup.startup", CheckStatus.FAIL),
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.NOT_READY


def test_m5_multi_component_one_component_build_fails_is_not_ready():
    checks = [
        _check("build.build", CheckStatus.PASS),  # component A
        _check("build.build", CheckStatus.FAIL),  # component B
        _check("startup.startup", CheckStatus.PASS),
    ]
    r = evaluate(checks)
    assert r.verdict == DeploymentReadinessVerdict.NOT_READY


def test_m5_multi_component_one_component_na_does_not_affect_verdict():
    checks = [
        _check("build.build", CheckStatus.PASS),  # component A (Java)
        _check("build.build", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),  # component B (Flask)
        _check("startup.startup", CheckStatus.PASS),
        _check("health.health_check", CheckStatus.PASS),
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.READY


def test_m5_health_na_and_startup_na_together_is_ready():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
        _check("health.health_check", CheckStatus.NOT_APPLICABLE, applicable=False, blocking=False),
    ]
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.READY


def test_m5_static_analyzer_unavailable_non_blocking_is_conditionally_ready():
    checks = [
        _check("build.build", CheckStatus.PASS),
        _check("startup.startup", CheckStatus.PASS),
        _check("security.static", CheckStatus.NOT_ASSESSED, category=CheckCategory.SECURITY, blocking=False),
    ]
    # non-advisory NOT_ASSESSED on a non-blocking check -> conditionally ready, never READY, never NOT_READY
    assert evaluate(checks).verdict == DeploymentReadinessVerdict.CONDITIONALLY_READY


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
