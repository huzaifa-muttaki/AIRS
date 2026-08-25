"""
Individual check executor tests — covers the required fixture scenarios
from the Phase 2 spec. Docker/command execution is mocked via
CommandWorkspace itself (already unit-tested directly in
test_command_runner.py), matching this codebase's established
"mock the boundary, not the logic" convention. DB-backed checks
(docker.py, security.py, startup_health.py) use the real db_session
fixture against plain AnalysisResult/Finding rows.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from app.analysis.deployment.checks import build as build_check
from app.analysis.deployment.checks import configuration as configuration_check
from app.analysis.deployment.checks import dependencies as dependencies_check
from app.analysis.deployment.checks import docker as docker_check
from app.analysis.deployment.checks import security as security_check
from app.analysis.deployment.checks import startup_health as startup_health_check
from app.analysis.deployment.checks import structure as structure_check
from app.analysis.deployment.checks import tests as tests_check
from app.analysis.deployment.contracts import PlannedCheck
from app.analysis.sandbox.command_runner import CommandResult
from app.models.analysis_result import AnalysisResult
from app.models.enums import CheckCategory, CheckStatus, ComponentRole, FindingCategory, PipelineStage, ProjectType, Severity
from app.models.finding import Finding
from app.models.project_component import ProjectComponent
from app.models.project_profile import ProjectProfile


def _plan(check_id, category=CheckCategory.PROJECT_STRUCTURE, applicable=True, blocking=True):
    return PlannedCheck(check_id=check_id, category=category, applicable=applicable, reason="test", blocking=blocking)


def _profile(**overrides):
    defaults = dict(
        project_id="p1",
        primary_language="Python",
        detected_languages=["Python"],
        framework=None,
        project_type=ProjectType.WEB_API,
        entry_point="app.py",
        dependency_manifest="requirements.txt",
        test_framework=None,
        build_system=None,
        package_manager=None,
        docker_detected=False,
        deployment_config_detected=False,
        environment_variables_detected=False,
        detector_version="v1",
    )
    defaults.update(overrides)
    return ProjectProfile(**defaults)


def _component(**overrides):
    defaults = dict(
        role=ComponentRole.UNKNOWN,
        root_path="",
        primary_language="Python",
        detected_languages=["Python"],
        framework=None,
        project_type=ProjectType.WEB_API,
        entry_point="app.py",
        dependency_manifest="requirements.txt",
        test_framework=None,
        build_system=None,
        package_manager=None,
    )
    defaults.update(overrides)
    return ProjectComponent(**defaults)


# ---------------------------------------------------------------- A1


def test_entry_point_exists_passes(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n")
    result = structure_check.run(_plan("structure.entry_point"), _component(entry_point="app.py"), tmp_path)
    assert result.status == CheckStatus.PASS


def test_entry_point_missing_fails(tmp_path):
    result = structure_check.run(_plan("structure.entry_point"), _component(entry_point="app.py"), tmp_path)
    assert result.status == CheckStatus.FAIL


def test_entry_point_not_detected_is_not_assessed(tmp_path):
    result = structure_check.run(_plan("structure.entry_point"), _component(entry_point=None), tmp_path)
    assert result.status == CheckStatus.NOT_ASSESSED


def test_entry_point_not_applicable_is_honored_even_when_a_file_exists(tmp_path):
    """Regression: the executor must defer to the plan's applicability
    decision, not silently re-evaluate on its own. A LIBRARY_PACKAGE (or
    UNKNOWN) component can still have a coincidentally-detected
    entry_point (e.g. a __main__.py) — plan.py deliberately marks A1
    not-applicable for those project types, and the executor must not
    override that into a PASS/FAIL just because the file happens to
    exist on disk."""
    (tmp_path / "app.py").write_text("print('hi')\n")
    plan = _plan("structure.entry_point", applicable=False, blocking=False)
    result = structure_check.run(plan, _component(entry_point="app.py", project_type=ProjectType.LIBRARY_PACKAGE), tmp_path)
    assert result.status == CheckStatus.NOT_APPLICABLE
    assert result.applicable is False


# ---------------------------------------------------------------- B2 (dependency install)


def test_dependency_install_success(monkeypatch, tmp_path):
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\n")

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(command="pip install", exit_code=0, stdout="ok", stderr="", duration_ms=10, timed_out=False)
    monkeypatch.setattr(dependencies_check, "CommandWorkspace", lambda image, path: fake_ws)

    result = dependencies_check.run_install_check(_plan("dependencies.install"), _component(), tmp_path)
    assert result.status == CheckStatus.PASS


def test_dependency_install_failure(monkeypatch, tmp_path):
    (tmp_path / "requirements.txt").write_text("nonexistent-pkg-xyz==1.0.0\n")

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="pip install", exit_code=1, stdout="", stderr="ERROR: no matching distribution", duration_ms=10, timed_out=False
    )
    monkeypatch.setattr(dependencies_check, "CommandWorkspace", lambda image, path: fake_ws)

    result = dependencies_check.run_install_check(_plan("dependencies.install"), _component(), tmp_path)
    assert result.status == CheckStatus.FAIL
    assert result.evidence["exitCode"] == 1


def test_dependency_install_not_applicable_for_empty_manifest(tmp_path):
    (tmp_path / "requirements.txt").write_text("# nothing here\n")
    result = dependencies_check.run_install_check(_plan("dependencies.install"), _component(), tmp_path)
    assert result.status == CheckStatus.NOT_APPLICABLE


def test_dependency_install_not_assessed_for_unsupported_language(tmp_path):
    (tmp_path / "go.mod").write_text("module x\n")
    result = dependencies_check.run_install_check(
        _plan("dependencies.install"), _component(primary_language="Go", dependency_manifest="go.mod"), tmp_path
    )
    assert result.status == CheckStatus.NOT_ASSESSED


# ---------------------------------------------------------------- D2 (test execution)


def test_failing_tests_reported_as_fail(monkeypatch, tmp_path):
    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.side_effect = [
        CommandResult(command="pip install", exit_code=0, stdout="", stderr="", duration_ms=5, timed_out=False),
        CommandResult(command="pytest", exit_code=1, stdout="4 failed, 23 passed", stderr="", duration_ms=100, timed_out=False),
    ]
    monkeypatch.setattr(tests_check, "CommandWorkspace", lambda image, path: fake_ws)

    result = tests_check.run_execution_check(
        _plan("tests.execution"), _component(test_framework="pytest", dependency_manifest="requirements.txt"), tmp_path
    )
    assert result.status == CheckStatus.FAIL


def test_no_tests_detected_is_not_applicable_not_pass():
    plan = _plan("tests.execution", applicable=False)
    result = tests_check.run_execution_check(plan, _component(test_framework=None), None)
    assert result.status == CheckStatus.NOT_APPLICABLE
    assert result.status != CheckStatus.PASS


def test_unsupported_test_framework_is_not_assessed(tmp_path):
    result = tests_check.run_execution_check(
        _plan("tests.execution"), _component(test_framework="mocha", primary_language="JavaScript"), tmp_path
    )
    assert result.status == CheckStatus.NOT_ASSESSED


# ---------------------------------------------------------------- E1/F1 crash + working/failing health


def test_startup_crash_reported_as_fail(db_session):
    job_id = "job-crash"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_run",
            status="crashed",
            raw_output={"host_port": None, "exit_code": 1, "reason": "app crashed on boot"},
        )
    )
    db_session.commit()

    result = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True)
    )
    assert result.status == CheckStatus.FAIL


def test_working_health_check_passes_when_startup_passed(db_session):
    job_id = "job-healthy"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_run",
            status="ok",
            raw_output={"host_port": 54321, "exit_code": None, "reason": None},
        )
    )
    db_session.commit()

    startup_result = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True)
    )
    health_result = startup_health_check.run_health_check(
        _plan("health.health_check"), db_session, job_id, _profile(docker_detected=True), startup_result
    )
    assert startup_result.status == CheckStatus.PASS
    assert health_result.status == CheckStatus.PASS


def test_health_check_not_assessed_when_startup_failed(db_session):
    job_id = "job-unhealthy"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_run",
            status="unhealthy",
            raw_output={"host_port": None, "reason": "timed out"},
        )
    )
    db_session.commit()

    startup_result = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True)
    )
    health_result = startup_health_check.run_health_check(
        _plan("health.health_check"), db_session, job_id, _profile(docker_detected=True), startup_result
    )
    assert startup_result.status == CheckStatus.FAIL
    assert health_result.status == CheckStatus.NOT_ASSESSED


def test_startup_not_assessed_for_non_docker_project(db_session):
    result = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, "job-x", _profile(docker_detected=False)
    )
    assert result.status == CheckStatus.NOT_ASSESSED


# ---------------------------------------------------------------- G1/G2 docker build success/failure, no docker


def test_docker_build_success(db_session):
    job_id = "job-build-ok"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_build",
            status="ok",
            raw_output={"image_id": "sha256:abc", "exposed_port": 8000, "reason": None},
        )
    )
    db_session.commit()
    result = docker_check.run_build_check(_plan("docker.build"), db_session, job_id)
    assert result.status == CheckStatus.PASS


def test_docker_build_failure(db_session):
    job_id = "job-build-fail"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_build",
            status="error",
            raw_output={"reason": "COPY failed: file not found"},
        )
    )
    db_session.commit()
    result = docker_check.run_build_check(_plan("docker.build"), db_session, job_id)
    assert result.status == CheckStatus.FAIL


def test_no_docker_is_not_applicable(db_session):
    plan = _plan("docker.build", applicable=False)
    result = docker_check.run_build_check(plan, db_session, "job-no-docker")
    assert result.status == CheckStatus.NOT_APPLICABLE


def test_container_startup_not_applicable_when_build_failed(db_session):
    job_id = "job-build-then-fail"
    db_session.add(
        AnalysisResult(
            job_id=job_id,
            stage=PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_build",
            status="error",
            raw_output={"reason": "build failed"},
        )
    )
    db_session.commit()

    build_result = docker_check.run_build_check(_plan("docker.build"), db_session, job_id)
    assert build_result.status == CheckStatus.FAIL

    result = docker_check.run_container_startup_check(_plan("docker.container_startup"), db_session, job_id, build_result)
    assert result.status == CheckStatus.NOT_APPLICABLE  # nothing to start — never blames the container for a build problem


# ---------------------------------------------------------------- H1 security


def test_critical_security_finding_blocks(db_session):
    job_id = "job-critical"
    db_session.add(AnalysisResult(job_id=job_id, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", status="ok", raw_output={}))
    db_session.add(
        Finding(job_id=job_id, severity=Severity.CRITICAL, category=FindingCategory.SECURITY, title="Hardcoded secret")
    )
    db_session.commit()

    result = security_check.run(_plan("security.static", category=CheckCategory.SECURITY), db_session, job_id)
    assert result.status == CheckStatus.FAIL
    assert result.blocking is True


def test_low_medium_findings_do_not_fail(db_session):
    job_id = "job-lowmed"
    db_session.add(AnalysisResult(job_id=job_id, stage=PipelineStage.STATIC_ANALYSIS, tool_name="bandit", status="ok", raw_output={}))
    db_session.add(Finding(job_id=job_id, severity=Severity.LOW, category=FindingCategory.SECURITY, title="minor"))
    db_session.add(Finding(job_id=job_id, severity=Severity.MEDIUM, category=FindingCategory.SECURITY, title="moderate"))
    db_session.commit()

    result = security_check.run(_plan("security.static", category=CheckCategory.SECURITY), db_session, job_id)
    assert result.status == CheckStatus.PASS
    assert result.blocking is False


def test_security_not_assessed_when_static_analysis_never_ran(db_session):
    result = security_check.run(_plan("security.static", category=CheckCategory.SECURITY), db_session, "job-never-ran")
    assert result.status == CheckStatus.NOT_ASSESSED


# ---------------------------------------------------------------- I1 configuration — never exposes values


def test_environment_check_never_exposes_values_only_boolean():
    profile = _profile(environment_variables_detected=True)
    result = configuration_check.run(_plan("configuration.environment", category=CheckCategory.CONFIGURATION), profile)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert result.blocking is False
    assert result.evidence == {"configurationDocumented": True}  # boolean only, no variable names/values


def test_environment_check_conservative_even_when_documented():
    """Decision 3: presence of .env.example must NOT be read as PASS."""
    profile = _profile(environment_variables_detected=True)
    result = configuration_check.run(_plan("configuration.environment", category=CheckCategory.CONFIGURATION), profile)
    assert result.status != CheckStatus.PASS


# ---------------------------------------------------------------- Part 2 honesty rule: unsupported language


def test_unsupported_language_with_real_manifest_is_not_assessed_not_applicable_not_fail(tmp_path):
    """The exact scenario from the product spec: AIRS detects a real Go
    project (a genuine go.mod exists — Phase 1 actually detects this
    today) but has no Go execution support. The result must be
    NOT_ASSESSED with an explanation, never NOT_APPLICABLE (which would
    read as "this doesn't matter") and never FAIL (which would falsely
    claim the project is broken)."""
    (tmp_path / "go.mod").write_text("module example.com/app\n\ngo 1.22\n")
    plan = _plan("dependencies.install", applicable=True)  # plan.py now marks this applicable — see test_deployment_plan.py
    component = _component(primary_language="Go", dependency_manifest="go.mod")

    result = dependencies_check.run_install_check(plan, component, tmp_path)

    assert result.status == CheckStatus.NOT_ASSESSED
    assert result.status != CheckStatus.NOT_APPLICABLE
    assert result.status != CheckStatus.FAIL
    assert "does not yet support" in result.summary
    assert "Go" in result.summary
