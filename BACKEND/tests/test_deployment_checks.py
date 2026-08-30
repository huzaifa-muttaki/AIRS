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


def _plan(check_id, category=CheckCategory.PROJECT_STRUCTURE, applicable=True, blocking=True, advisory=False):
    return PlannedCheck(
        check_id=check_id,
        category=category,
        applicable=applicable,
        reason="test",
        blocking=blocking and not advisory,
        advisory=advisory,
    )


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


# ---------------------------------------------------------------- B3 (dependency vulnerabilities, M2 advisory)


def _dep_scan_row(job_id, *, outcome="analyzed", ecosystem="PyPI", package_count=5, severity_counts=None, detail="", component_id=None):
    return AnalysisResult(
        job_id=job_id,
        stage=PipelineStage.DEPENDENCY_VALIDATION,
        tool_name="dependency-scan",
        status="ok" if outcome == "analyzed" else outcome,
        raw_output={
            "ecosystem": ecosystem,
            "outcome": outcome,
            "package_count": package_count,
            "severity_counts": severity_counts or {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "detail": detail,
            "component_id": component_id,
        },
    )


def test_vulnerability_check_pass_when_scan_ran_and_found_nothing(db_session):
    job_id = "job-dep-clean"
    db_session.add(_dep_scan_row(job_id, outcome="analyzed", package_count=12))
    db_session.commit()
    result = dependencies_check.run_vulnerability_check(
        _plan("dependencies.vulnerabilities", category=CheckCategory.DEPENDENCIES, advisory=True), _component(), db_session, job_id
    )
    assert result.status == CheckStatus.PASS
    assert "12 package(s)" in result.summary
    assert result.advisory is True


def test_vulnerability_check_fail_is_advisory_and_says_it_does_not_change_the_verdict(db_session):
    job_id = "job-dep-vuln"
    db_session.add(
        _dep_scan_row(job_id, outcome="analyzed", package_count=8, severity_counts={"critical": 1, "high": 2, "medium": 0, "low": 0})
    )
    db_session.commit()
    result = dependencies_check.run_vulnerability_check(
        _plan("dependencies.vulnerabilities", category=CheckCategory.DEPENDENCIES, advisory=True), _component(), db_session, job_id
    )
    assert result.status == CheckStatus.FAIL
    assert result.advisory is True
    assert "does not change the deployment verdict" in result.summary
    assert "1 critical" in result.summary


def test_vulnerability_check_scanner_unavailable_is_not_assessed_never_pass(db_session):
    job_id = "job-dep-unavail"
    db_session.add(_dep_scan_row(job_id, outcome="unavailable", package_count=0, detail="OSV.dev could not be reached"))
    db_session.commit()
    result = dependencies_check.run_vulnerability_check(
        _plan("dependencies.vulnerabilities", category=CheckCategory.DEPENDENCIES, advisory=True), _component(), db_session, job_id
    )
    assert result.status == CheckStatus.NOT_ASSESSED
    assert "could not be completed" in result.summary


def test_vulnerability_check_no_rows_is_not_assessed(db_session):
    result = dependencies_check.run_vulnerability_check(
        _plan("dependencies.vulnerabilities", category=CheckCategory.DEPENDENCIES, advisory=True), _component(), db_session, "job-none"
    )
    assert result.status == CheckStatus.NOT_ASSESSED


def test_vulnerability_check_not_applicable_for_unsupported_language(db_session):
    result = dependencies_check.run_vulnerability_check(
        _plan("dependencies.vulnerabilities", category=CheckCategory.DEPENDENCIES, applicable=False, advisory=True),
        _component(primary_language="Go"),
        db_session,
        "job-x",
    )
    assert result.status == CheckStatus.NOT_APPLICABLE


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


def test_startup_crash_reported_as_fail(db_session, tmp_path):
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
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True), tmp_path
    )
    assert result.status == CheckStatus.FAIL


def test_working_health_check_passes_when_startup_passed(db_session, tmp_path):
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
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True), tmp_path
    )
    health_result = startup_health_check.run_health_check(
        _plan("health.health_check"), db_session, job_id, _profile(docker_detected=True), startup_result
    )
    assert startup_result.status == CheckStatus.PASS
    assert health_result.status == CheckStatus.PASS


def test_health_check_not_assessed_when_startup_failed(db_session, tmp_path):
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
        _plan("startup.startup"), db_session, job_id, _profile(docker_detected=True), tmp_path
    )
    health_result = startup_health_check.run_health_check(
        _plan("health.health_check"), db_session, job_id, _profile(docker_detected=True), startup_result
    )
    assert startup_result.status == CheckStatus.FAIL
    assert health_result.status == CheckStatus.NOT_ASSESSED


def _non_docker_profile(tmp_path):
    """A single-component non-Docker Python web API with its entry point
    on disk — the shape the non-Docker startup check actually runs on."""
    (tmp_path / "app.py").write_text("import time\ntime.sleep(999)\n")
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\n")
    profile = _profile(docker_detected=False)
    profile.components = [_component(entry_point="app.py", project_type=ProjectType.WEB_API)]
    return profile


def test_non_docker_startup_passes_when_the_app_responds(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import ServiceProbeResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="pip install", exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False
    )
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="responded", http_status=200, port=8000, logs="Uvicorn running on http://0.0.0.0:8000",
        detail="Application responded with HTTP 200 on port 8000.", duration_ms=1200,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _non_docker_profile(tmp_path)
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-nd", profile, tmp_path)
    health = startup_health_check.run_health_check(_plan("health.health_check"), db_session, "job-nd", profile, startup)

    assert startup.status == CheckStatus.PASS
    assert startup.evidence["strategy"] == "non-docker"
    assert startup.evidence["httpStatus"] == 200
    assert health.status == CheckStatus.PASS


def test_non_docker_startup_fails_when_start_command_exits_immediately(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import ServiceProbeResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="pip install", exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False
    )
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="exited_early", http_status=None, port=None,
        logs="Traceback (most recent call last):\nModuleNotFoundError: No module named 'flask'",
        detail="The start command exited (code 1) instead of staying up as a service.", duration_ms=800,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _non_docker_profile(tmp_path)
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-nd2", profile, tmp_path)
    assert startup.status == CheckStatus.FAIL
    assert "exited" in startup.summary.lower()


def test_non_docker_startup_not_assessed_when_no_start_command(db_session, tmp_path, monkeypatch):
    profile = _profile(docker_detected=False)
    # A component with no entry point and no start script — nothing safe to run.
    profile.components = [_component(entry_point=None, project_type=ProjectType.WEB_API)]
    result = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, "job-nd3", profile, tmp_path
    )
    assert result.status == CheckStatus.NOT_ASSESSED


def test_vite_spa_startup_is_not_applicable_not_a_fabricated_node_run(db_session, tmp_path):
    """Regression (CoreCampus): a Vite React SPA has no server — AIRS must
    NOT fall back to `node src/main.jsx` (a browser module) and report a
    misleading ERR_UNKNOWN_FILE_EXTENSION failure. startup.startup is
    NOT_APPLICABLE; health follows as NOT_ASSESSED."""
    profile = _profile(
        docker_detected=False,
        primary_language="JavaScript",
        framework="React",
        project_type=ProjectType.WEB_APPLICATION,
        build_system="vite",
    )
    profile.components = [
        _component(
            role=ComponentRole.FRONTEND,
            primary_language="JavaScript",
            detected_languages=["JavaScript"],
            framework="React",
            project_type=ProjectType.WEB_APPLICATION,
            entry_point="src/main.jsx",
            dependency_manifest="package.json",
            build_system="vite",
            package_manager="npm",
        )
    ]
    # Plan is what decides applicability for a SPA.
    from app.analysis.deployment.plan import generate_plan

    startup_plan = next(c for c in generate_plan(profile) if c.check_id == "startup.startup")
    assert startup_plan.applicable is False

    startup = startup_health_check.run_startup_check(startup_plan, db_session, "job-spa", profile, tmp_path)
    assert startup.status == CheckStatus.NOT_APPLICABLE
    assert "node" not in (startup.evidence.get("command", "") if startup.evidence else "")

    health_plan = next(c for c in generate_plan(profile) if c.check_id == "health.health_check")
    health = startup_health_check.run_health_check(health_plan, db_session, "job-spa", profile, startup)
    # No server exists to probe — genuinely inapplicable, not an evidence gap.
    assert health.status == CheckStatus.NOT_APPLICABLE


def test_vite_spa_with_a_real_preview_start_command_is_executed(db_session, tmp_path, monkeypatch):
    """A SPA that carries an explicit production preview/server command
    (e.g. from a package.json `start` script) IS run — the author declared
    how to serve it."""
    from app.analysis.sandbox.command_runner import ServiceProbeResult

    (tmp_path / "package.json").write_text('{"name": "spa", "scripts": {"start": "vite preview --port 8000"}}\n')
    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="npm install", exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False
    )
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="responded", http_status=200, port=8000, logs="",
        detail="Application responded with HTTP 200 on port 8000.", duration_ms=900,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _profile(docker_detected=False, primary_language="JavaScript", project_type=ProjectType.WEB_APPLICATION)
    profile.components = [
        _component(
            role=ComponentRole.FRONTEND,
            primary_language="JavaScript",
            detected_languages=["JavaScript"],
            framework="React",
            project_type=ProjectType.WEB_APPLICATION,
            entry_point="src/main.jsx",
            dependency_manifest="package.json",
            build_system="vite",
            package_manager="npm",
            start_command="npm run start",
        )
    ]
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-spa2", profile, tmp_path)
    assert startup.status == CheckStatus.PASS
    fake_ws.start_service_and_probe.assert_called_once()


def test_node_backend_with_real_start_command_still_executes_normally(db_session, tmp_path, monkeypatch):
    """The SPA guard must not touch a genuine Node backend — an Express
    API with an entry point still gets a real startup probe."""
    from app.analysis.sandbox.command_runner import ServiceProbeResult

    (tmp_path / "server.js").write_text("require('http').createServer(()=>{}).listen(3000)\n")
    (tmp_path / "package.json").write_text('{"name": "api", "dependencies": {"express": "^4"}}\n')
    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="npm install", exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False
    )
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="responded", http_status=200, port=3000, logs="listening",
        detail="Application responded with HTTP 200 on port 3000.", duration_ms=700,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _profile(docker_detected=False, primary_language="JavaScript", project_type=ProjectType.WEB_API)
    profile.components = [
        _component(
            role=ComponentRole.BACKEND,
            primary_language="JavaScript",
            detected_languages=["JavaScript"],
            framework="Express",
            project_type=ProjectType.WEB_API,
            entry_point="server.js",
            dependency_manifest="package.json",
            package_manager="npm",
        )
    ]
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-node-api", profile, tmp_path)
    assert startup.status == CheckStatus.PASS
    assert startup.evidence["command"] == "node server.js"


# ---------------------------------------------------------------- C-1 Java non-Docker startup


def _java_service_profile():
    profile = _profile(docker_detected=False, primary_language="Java", project_type=ProjectType.WEB_API)
    profile.components = [
        _component(
            role=ComponentRole.BACKEND,
            primary_language="Java",
            detected_languages=["Java"],
            framework="Spring Boot",
            project_type=ProjectType.WEB_API,
            entry_point="src/main/java/com/x/App.java",
            dependency_manifest="pom.xml",
            build_system="maven",
        )
    ]
    return profile


def test_java_pick_runnable_jar_filters_aux_artifacts():
    from app.analysis.deployment.adapters import JavaAdapter

    listing = "\n".join(
        [
            "target/app-1.0.0.jar",
            "target/app-1.0.0-sources.jar",
            "target/app-1.0.0-javadoc.jar",
            "target/original-app-1.0.0.jar",
        ]
    )
    assert JavaAdapter.pick_runnable_jar(listing) == "target/app-1.0.0.jar"
    # ambiguous -> None (honest NOT_ASSESSED, never a guess)
    assert JavaAdapter.pick_runnable_jar("build/libs/a.jar\nbuild/libs/b.jar") is None
    assert JavaAdapter.pick_runnable_jar("") is None
    # Gradle's non-fat -plain.jar is filtered
    assert JavaAdapter.pick_runnable_jar("build/libs/svc.jar\nbuild/libs/svc-plain.jar") == "build/libs/svc.jar"


def test_java_non_docker_startup_builds_then_runs_the_jar_and_probes(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import CommandResult, ServiceProbeResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws

    def _run(cmd, timeout_seconds=None):
        joined = " ".join(cmd)
        if "package" in joined:  # mvn package
            return CommandResult(command=joined, exit_code=0, stdout="BUILD SUCCESS", stderr="", duration_ms=1, timed_out=False)
        if joined.startswith("sh -c") and "ls" in joined:  # jar listing
            return CommandResult(command=joined, exit_code=0, stdout="target/app-1.0.0.jar\n", stderr="", duration_ms=1, timed_out=False)
        return CommandResult(command=joined, exit_code=0, stdout="", stderr="", duration_ms=1, timed_out=False)

    fake_ws.run.side_effect = _run
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="responded", http_status=200, port=8080, logs="Started App in 3.1 seconds",
        detail="Application responded with HTTP 200 on port 8080.", duration_ms=3200,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _java_service_profile()
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-java", profile, tmp_path)

    assert startup.status == CheckStatus.PASS
    assert startup.evidence["command"] == "java -jar target/app-1.0.0.jar"
    assert startup.evidence["strategy"] == "non-docker"
    fake_ws.start_service_and_probe.assert_called_once()
    assert fake_ws.start_service_and_probe.call_args.kwargs["probe_with"] == "java"

    health = startup_health_check.run_health_check(_plan("health.health_check"), db_session, "job-java", profile, startup)
    assert health.status == CheckStatus.PASS


def test_java_non_docker_startup_package_failure_is_not_assessed(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import CommandResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws
    fake_ws.run.return_value = CommandResult(
        command="mvn package", exit_code=1, stdout="", stderr="[ERROR] BUILD FAILURE", duration_ms=1, timed_out=False
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _java_service_profile()
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-jf", profile, tmp_path)
    assert startup.status == CheckStatus.NOT_ASSESSED
    assert "packaging" in startup.summary.lower() or "build" in startup.summary.lower()
    fake_ws.start_service_and_probe.assert_not_called()


def test_java_non_docker_startup_reuses_a_failed_build_check(db_session, tmp_path, monkeypatch):
    """If build.build already FAILED for this component, don't repeat the
    doomed `mvn package` — reuse it as NOT_ASSESSED."""
    from app.analysis.deployment.contracts import CheckResult as _CR

    monkeypatch.setattr(
        startup_health_check, "CommandWorkspace", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not build"))
    )
    profile = _java_service_profile()
    cid = profile.components[0].id
    prior = [
        _CR(
            check_id="build.build", category=CheckCategory.BUILD, status=CheckStatus.FAIL, applicable=True,
            blocking=True, summary="Build failed (exit 1).", evidence={}, started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc), duration_ms=0, component_id=cid,
        )
    ]
    startup = startup_health_check.run_startup_check(
        _plan("startup.startup"), db_session, "job-jr", profile, tmp_path, prior_checks=prior
    )
    assert startup.status == CheckStatus.NOT_ASSESSED
    assert startup.evidence.get("reusedFromBuildCheck") is True


def test_java_non_docker_startup_ambiguous_jar_is_not_assessed(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import CommandResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws

    def _run(cmd, timeout_seconds=None):
        joined = " ".join(cmd)
        if "package" in joined:
            return CommandResult(command=joined, exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False)
        if "ls" in joined:
            return CommandResult(command=joined, exit_code=0, stdout="target/a.jar\ntarget/b.jar\n", stderr="", duration_ms=1, timed_out=False)
        return CommandResult(command=joined, exit_code=0, stdout="", stderr="", duration_ms=1, timed_out=False)

    fake_ws.run.side_effect = _run
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _java_service_profile()
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-ja", profile, tmp_path)
    assert startup.status == CheckStatus.NOT_ASSESSED
    assert "runnable jar" in startup.summary.lower()
    fake_ws.start_service_and_probe.assert_not_called()


def test_java_non_docker_startup_crash_is_fail_with_logs(db_session, tmp_path, monkeypatch):
    from app.analysis.sandbox.command_runner import CommandResult, ServiceProbeResult

    fake_ws = MagicMock()
    fake_ws.__enter__.return_value = fake_ws

    def _run(cmd, timeout_seconds=None):
        joined = " ".join(cmd)
        if "package" in joined:
            return CommandResult(command=joined, exit_code=0, stdout="ok", stderr="", duration_ms=1, timed_out=False)
        if "ls" in joined:
            return CommandResult(command=joined, exit_code=0, stdout="target/app.jar\n", stderr="", duration_ms=1, timed_out=False)
        return CommandResult(command=joined, exit_code=0, stdout="", stderr="", duration_ms=1, timed_out=False)

    fake_ws.run.side_effect = _run
    fake_ws.start_service_and_probe.return_value = ServiceProbeResult(
        status="exited_early", http_status=None, port=None,
        logs="Exception in thread \"main\" java.lang.IllegalStateException: no datasource",
        detail="The start command exited (code 1) instead of staying up as a service.", duration_ms=900,
    )
    monkeypatch.setattr(startup_health_check, "CommandWorkspace", lambda image, path: fake_ws)

    profile = _java_service_profile()
    startup = startup_health_check.run_startup_check(_plan("startup.startup"), db_session, "job-jc", profile, tmp_path)
    assert startup.status == CheckStatus.FAIL
    assert "exited" in startup.summary.lower()
    assert "IllegalStateException" in startup.evidence["logTail"]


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


def test_environment_check_not_applicable_when_nothing_detected():
    """Nothing to check -> NOT_APPLICABLE, not a permanent NOT_ASSESSED
    gap (which used to make the READY verdict unreachable for every
    project)."""
    profile = _profile(environment_variables_detected=False)
    result = configuration_check.run(_plan("configuration.environment", category=CheckCategory.CONFIGURATION), profile)
    assert result.status == CheckStatus.NOT_APPLICABLE
    assert result.applicable is False


def test_environment_check_is_advisory_when_documented_so_it_never_downgrades_verdict():
    """C-4: a .env.example is good practice, not a deployment gap. The
    check is still shown (NOT_ASSESSED), but advisory so the evaluator
    ignores it when deciding READY/NOT_READY."""
    profile = _profile(environment_variables_detected=True)
    plan = _plan("configuration.environment", category=CheckCategory.CONFIGURATION, advisory=True)
    result = configuration_check.run(plan, profile)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert result.advisory is True
    assert result.blocking is False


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
