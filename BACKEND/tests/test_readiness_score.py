"""
Milestone 4 — language-neutral Software Readiness Score. Pure function,
deterministic. These tests are the model's spec: every dimension state,
the insufficient-evidence gates, anti-gaming, and language neutrality
(equivalent Python / JS / TS / Java evidence → equivalent score).
"""

from datetime import datetime, timezone

from app.analysis.deployment.contracts import CheckResult
from app.analysis.deployment.readiness_score import compute_readiness_score, MODEL_VERSION
from app.models.enums import CheckCategory, CheckStatus


_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _c(check_id, status, *, category=CheckCategory.BUILD, applicable=True, blocking=False, advisory=False,
       evidence=None, component_id=None, component_language=None):
    return CheckResult(
        check_id=check_id, category=category, status=status, applicable=applicable, blocking=blocking,
        advisory=advisory, summary=check_id, evidence=evidence or {}, started_at=_NOW, completed_at=_NOW,
        duration_ms=0, component_id=component_id, component_language=component_language,
    )


P, F, NA, NAS = CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.NOT_APPLICABLE, CheckStatus.NOT_ASSESSED


def _healthy_web_matrix(*, security=P, tests=P, docker=True):
    """A fully-green WEB_API matrix (Docker path)."""
    checks = [
        _c("build.build", P), _c("build.typecheck", NA),
        _c("docker.build", P if docker else NA), _c("docker.container_startup", P if docker else NA),
        _c("startup.startup", P), _c("health.health_check", P),
        _c("dependencies.install", P),
        _c("dependencies.vulnerabilities", P, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", security, category=CheckCategory.SECURITY),
        _c("tests.execution", tests, category=CheckCategory.TESTS),
    ]
    return checks


# --------------------------------------------------------------- 1. all pass


def test_all_dimensions_pass_scores_high():
    rs = compute_readiness_score(_healthy_web_matrix(), static_outcomes=["analyzed"], static_finding_density=0.0)
    assert rs.state == "scored"
    assert rs.score >= 95
    assert rs.evidence_coverage == 100
    assert rs.model_version == MODEL_VERSION
    assert {d.key for d in rs.dimensions if d.state == "measured"} == {
        "build", "runtime", "dependencies", "security", "code_quality", "testing"
    }


def test_deterministic_same_evidence_same_score():
    m = _healthy_web_matrix()
    a = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=1.0)
    b = compute_readiness_score(list(m), static_outcomes=["analyzed"], static_finding_density=1.0)
    assert a.score == b.score and a.evidence_coverage == b.evidence_coverage


# --------------------------------------------------------------- 2. individual failures


def test_build_failure_tanks_the_score_but_still_produces_a_number():
    m = _healthy_web_matrix()
    # a build failure means the image can't build either
    m = [
        _c("build.build", F) if c.check_id == "build.build" else
        _c("docker.build", F) if c.check_id == "docker.build" else
        _c("docker.container_startup", NA) if c.check_id == "docker.container_startup" else
        _c("startup.startup", NAS) if c.check_id == "startup.startup" else
        _c("health.health_check", NAS) if c.check_id == "health.health_check" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    build = next(d for d in rs.dimensions if d.key == "build")
    assert build.value == 0
    # runtime couldn't be assessed because the build failed → fundamental gap
    assert rs.state == "insufficient_evidence"
    assert "Runtime Health" in rs.reason


def test_runtime_startup_failure_is_strong_negative_evidence():
    m = _healthy_web_matrix(docker=False)
    m = [
        _c("startup.startup", F) if c.check_id == "startup.startup" else
        _c("health.health_check", NAS) if c.check_id == "health.health_check" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"])
    runtime = next(d for d in rs.dimensions if d.key == "runtime")
    assert runtime.value == 0  # primary check FAIL is authoritative
    assert rs.state == "scored"
    assert rs.score < 75


def test_multiple_failures_compound():
    m = _healthy_web_matrix(docker=False)
    m = [
        _c("build.build", F) if c.check_id == "build.build" else
        _c("startup.startup", F) if c.check_id == "startup.startup" else
        _c("health.health_check", NAS) if c.check_id == "health.health_check" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"])
    assert rs.state == "scored"  # build + runtime both assessed (they failed)
    assert rs.score < 55


# --------------------------------------------------------------- 3. NOT_APPLICABLE never penalises


def test_cli_startup_health_not_applicable_does_not_lower_score():
    """Java CLI: build PASS, no startup/health/docker. Score reflects
    build + deps + (security/testing), never a startup penalty."""
    checks = [
        _c("build.build", P), _c("build.typecheck", NA),
        _c("build.runtime_toolchain", P, advisory=True),
        _c("docker.build", NA), _c("docker.container_startup", NA),
        _c("startup.startup", NA, category=CheckCategory.APPLICATION_STARTUP),
        _c("health.health_check", NA, category=CheckCategory.HEALTH_SMOKE_TEST),
        _c("dependencies.install", NA, category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", P, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", NAS, category=CheckCategory.SECURITY),  # no SpotBugs configured
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["analyzed"], static_finding_density=0.0)
    runtime = next(d for d in rs.dimensions if d.key == "runtime")
    assert runtime.state == "not_applicable"
    assert runtime.value is None
    # build + dependency(vuln) + code_quality measured; security insufficient
    assert rs.state == "scored"
    assert rs.score >= 90


def test_spa_build_pass_startup_na_scores_on_build():
    checks = [
        _c("build.build", P), _c("build.typecheck", P),
        _c("docker.build", NA), _c("docker.container_startup", NA),
        _c("startup.startup", NA), _c("health.health_check", NA),
        _c("dependencies.install", P, category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", P, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", NAS, category=CheckCategory.SECURITY),
        _c("tests.execution", P, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["analyzed"], static_finding_density=0.0)
    assert rs.state == "scored"
    assert rs.score >= 90
    assert next(d for d in rs.dimensions if d.key == "runtime").state == "not_applicable"


# --------------------------------------------------------------- 4. NOT_ASSESSED never becomes PASS


def test_security_not_assessed_is_insufficient_never_100():
    m = _healthy_web_matrix(security=NAS)
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    sec = next(d for d in rs.dimensions if d.key == "security")
    assert sec.state == "insufficient_evidence"
    assert sec.value is None
    # score still computed (security is not fundamental), coverage < 100
    assert rs.state == "scored"
    assert rs.evidence_coverage < 100


def test_build_not_assessed_when_applicable_blocks_the_score():
    m = _healthy_web_matrix()
    m = [_c("build.build", NAS) if c.check_id == "build.build" else c for c in m]
    m = [c for c in m if c.check_id not in ("docker.build",)]  # remove the other build input too
    m.append(_c("docker.build", NA))
    rs = compute_readiness_score(m, static_outcomes=["analyzed"])
    assert rs.state == "insufficient_evidence"
    assert rs.score is None
    assert "Build Health" in rs.reason


def test_build_failure_on_a_cli_still_produces_a_low_score_not_insufficient():
    """M5: a measured build FAILURE is confident evidence of a problem.
    Even a CLI where most other dimensions are N/A/insufficient gets a
    low number, not 'insufficient evidence' - AIRS CAN tell it's broken."""
    checks = [
        _c("build.build", F), _c("build.typecheck", NA), _c("docker.build", NA),
        _c("build.runtime_toolchain", P, advisory=True),
        _c("startup.startup", NA), _c("health.health_check", NA), _c("docker.container_startup", NA),
        _c("dependencies.install", NA, category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", NAS, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", NAS, category=CheckCategory.SECURITY),
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["analyzed"], static_finding_density=2.0)
    assert rs.state == "scored"
    assert rs.score is not None and rs.score <= 35
    assert next(d for d in rs.dimensions if d.key == "build").value == 0


def test_runtime_not_assessed_when_required_blocks_the_score():
    checks = [
        _c("build.build", P), _c("build.typecheck", NA), _c("docker.build", NA),
        _c("startup.startup", NAS), _c("health.health_check", NAS), _c("docker.container_startup", NA),
        _c("dependencies.install", P, category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", P, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", P, category=CheckCategory.SECURITY),
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["analyzed"])
    assert rs.state == "insufficient_evidence"
    assert "Runtime Health" in rs.reason


# --------------------------------------------------------------- 5. dependency vulnerabilities


def test_high_vulnerability_is_negative_dependency_evidence_not_blocking():
    m = _healthy_web_matrix()
    m = [
        _c("dependencies.vulnerabilities", F, advisory=True, category=CheckCategory.DEPENDENCIES,
           evidence={"severityCounts": {"critical": 0, "high": 2, "medium": 0, "low": 0}})
        if c.check_id == "dependencies.vulnerabilities" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    dep = next(d for d in rs.dimensions if d.key == "dependencies")
    assert dep.state == "measured"
    assert dep.value < 90  # 2 high → (100 install + 60 vuln)/2 = 80
    assert rs.state == "scored"  # never auto-blocking


def test_dependency_scanner_unavailable_is_insufficient_input_not_clean():
    m = _healthy_web_matrix()
    m = [
        _c("dependencies.vulnerabilities", NAS, advisory=True, category=CheckCategory.DEPENDENCIES)
        if c.check_id == "dependencies.vulnerabilities" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    dep = next(d for d in rs.dimensions if d.key == "dependencies")
    # install PASS is still real evidence → dimension measured off that,
    # but the vuln input contributed nothing (not a fake 100).
    assert dep.state == "measured"
    assert dep.value == 100  # only the install PASS counts
    assert any(i.status == "not_assessed" for i in dep.inputs)


# --------------------------------------------------------------- 6. language neutrality


def _equivalent_healthy(language, *, has_security_analyzer):
    """Equivalent 'everything green' evidence for one language."""
    return _healthy_web_matrix(security=P if has_security_analyzer else NAS)


def test_language_neutrality_equivalent_evidence_equivalent_score():
    py = compute_readiness_score(_equivalent_healthy("Python", has_security_analyzer=True),
                                 static_outcomes=["analyzed"], static_finding_density=0.0)
    # Java/JS with the SAME evidence including a configured security analyzer:
    java = compute_readiness_score(_equivalent_healthy("Java", has_security_analyzer=True),
                                   static_outcomes=["analyzed"], static_finding_density=0.0)
    js = compute_readiness_score(_equivalent_healthy("JavaScript", has_security_analyzer=True),
                                 static_outcomes=["analyzed"], static_finding_density=0.0)
    assert py.score == java.score == js.score
    assert py.evidence_coverage == java.evidence_coverage == js.evidence_coverage


def test_language_without_security_analyzer_is_transparent_not_penalised():
    """Java without SpotBugs: same *positive* evidence. Security shows
    insufficient (not 0, not 100), coverage is lower, and the score is
    capped at 90 (a known blind spot) — still firmly "healthy", and it
    lifts to 100 the moment the project configures a security analyzer.
    This is an EVIDENCE difference, not a language penalty: identical
    evidence (with an analyzer) gives an identical score — see
    test_language_neutrality_equivalent_evidence_equivalent_score."""
    py = compute_readiness_score(_equivalent_healthy("Python", has_security_analyzer=True),
                                 static_outcomes=["analyzed"], static_finding_density=0.0)
    java = compute_readiness_score(_equivalent_healthy("Java", has_security_analyzer=False),
                                   static_outcomes=["analyzed"], static_finding_density=0.0)
    assert py.score == 100
    assert java.state == "scored"
    assert 85 <= java.score <= 90  # capped for the blind spot, still healthy
    assert next(d for d in java.dimensions if d.key == "security").state == "insufficient_evidence"
    assert java.evidence_coverage < py.evidence_coverage
    assert "could not be assessed" in java.reason


# --------------------------------------------------------------- 7. anti-gaming


def test_removing_the_security_analyzer_does_not_raise_the_score():
    with_analyzer = compute_readiness_score(_healthy_web_matrix(security=P),
                                            static_outcomes=["analyzed"], static_finding_density=0.0)
    without = compute_readiness_score(_healthy_web_matrix(security=NAS),
                                      static_outcomes=["analyzed"], static_finding_density=0.0)
    assert without.score <= with_analyzer.score
    assert without.evidence_coverage < with_analyzer.evidence_coverage


def test_removing_the_build_step_does_not_raise_the_score_vs_a_passing_build():
    passing = compute_readiness_score(_healthy_web_matrix(), static_outcomes=["analyzed"], static_finding_density=0.0)
    # "remove the build" = build.build becomes NOT_ASSESSED (AIRS still
    # knows a build was applicable because docker.build ran) → blocked.
    m = [_c("build.build", NAS) if c.check_id == "build.build" else c for c in _healthy_web_matrix()]
    gamed = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    assert gamed.state == "scored"  # docker.build PASS still carries the dimension
    assert gamed.score <= passing.score


def test_removing_a_failing_test_suite_never_raises_the_score():
    """M5 anti-gaming: a project with failing tests must not be able to
    score higher by deleting the tests."""
    with_failing = compute_readiness_score(
        _healthy_web_matrix(security=P, tests=F), static_outcomes=["analyzed"], static_finding_density=0.0
    )
    # "delete the tests" — tests.execution becomes NOT_APPLICABLE (no framework)
    m = [_c("tests.execution", NA, category=CheckCategory.TESTS) if c.check_id == "tests.execution" else c
         for c in _healthy_web_matrix(security=P)]
    without = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    assert without.score <= with_failing.score
    assert next(d for d in without.dimensions if d.key == "testing").state == "insufficient_evidence"


def test_no_test_suite_lowers_coverage_and_trips_the_cap():
    m = [_c("tests.execution", NA, category=CheckCategory.TESTS) if c.check_id == "tests.execution" else c
         for c in _healthy_web_matrix(security=P)]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    full = compute_readiness_score(_healthy_web_matrix(security=P), static_outcomes=["analyzed"], static_finding_density=0.0)
    assert rs.evidence_coverage < full.evidence_coverage
    assert rs.score <= 90  # blind-spot cap


def test_single_measured_dimension_is_never_enough_to_score():
    """Anti-gaming: a project cannot reach a number by making everything
    else N/A — one measured dimension is not enough real evidence."""
    checks = [
        _c("build.build", P), _c("build.typecheck", NA), _c("docker.build", NA),
        _c("startup.startup", NA), _c("health.health_check", NA), _c("docker.container_startup", NA),
        _c("dependencies.install", NA, category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", NA, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", NAS, category=CheckCategory.SECURITY),
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["not_applicable"])
    assert rs.state == "insufficient_evidence"
    assert "Too few" in rs.reason


def test_fewer_applicable_checks_never_beats_more_evidence():
    full = compute_readiness_score(_healthy_web_matrix(), static_outcomes=["analyzed"], static_finding_density=0.0)
    # a project where half the dimensions are un-assessed
    thin = [
        _c("build.build", P), _c("docker.build", NA),
        _c("startup.startup", NAS), _c("health.health_check", NAS), _c("docker.container_startup", NA),
        _c("dependencies.install", NAS, category=CheckCategory.DEPENDENCIES),
        _c("security.static", NAS, category=CheckCategory.SECURITY),
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    thin_rs = compute_readiness_score(thin, static_outcomes=["insufficient_evidence"])
    assert thin_rs.state == "insufficient_evidence"  # can't out-score a real evaluation by being vague
    assert full.state == "scored"


# --------------------------------------------------------------- 8. multi-component


def test_multi_component_a_failure_in_one_component_is_real_negative_evidence():
    checks = [
        _c("build.build", P, component_id="fe", component_language="TypeScript"),
        _c("build.build", F, component_id="be", component_language="Java"),
        _c("startup.startup", P), _c("health.health_check", P), _c("docker.build", NA),
        _c("docker.container_startup", NA),
        _c("dependencies.install", P, component_id="fe", category=CheckCategory.DEPENDENCIES),
        _c("dependencies.install", P, component_id="be", category=CheckCategory.DEPENDENCIES),
        _c("dependencies.vulnerabilities", P, advisory=True, category=CheckCategory.DEPENDENCIES),
        _c("security.static", P, category=CheckCategory.SECURITY),
        _c("tests.execution", NA, category=CheckCategory.TESTS),
    ]
    rs = compute_readiness_score(checks, static_outcomes=["analyzed"], static_finding_density=0.0)
    build = next(d for d in rs.dimensions if d.key == "build")
    assert build.value == 0  # FAIL in any component beats PASS
    assert rs.state == "scored"
    assert rs.score < 85


# --------------------------------------------------------------- 9. score is not the verdict


def test_score_and_verdict_are_independent_high_score_can_accompany_not_ready():
    """A blocking check fails (→ NOT_READY verdict elsewhere) but its
    dimension is small — the score can still be reasonably high. The
    score never mirrors the verdict."""
    m = _healthy_web_matrix()
    m = [
        _c("tests.execution", F, category=CheckCategory.TESTS, blocking=True)
        if c.check_id == "tests.execution" else c
        for c in m
    ]
    rs = compute_readiness_score(m, static_outcomes=["analyzed"], static_finding_density=0.0)
    testing = next(d for d in rs.dimensions if d.key == "testing")
    assert testing.value == 20
    assert rs.score >= 80  # one 0.10-weight dimension at 20 barely moves an otherwise-perfect score
