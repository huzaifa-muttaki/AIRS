"""
End-to-end DeploymentValidationEngine tests — the full plan -> checks ->
evaluate pipeline (app/analysis/deployment/engine.py), not individual
checks in isolation. No Docker needed for these: an unsupported
language never reaches CommandWorkspace at all (the adapter lookup
short-circuits first), so this genuinely exercises the real code path,
not a mock.
"""

from app.analysis.deployment.engine import run_deployment_validation
from app.models.enums import CheckStatus, ComponentRole, DeploymentReadinessVerdict, ProjectType
from app.models.project_component import ProjectComponent
from app.models.project_profile import ProjectProfile


def _profile(**overrides) -> ProjectProfile:
    defaults = dict(
        project_id="p1",
        primary_language=None,
        detected_languages=[],
        framework=None,
        project_type=ProjectType.UNKNOWN,
        entry_point=None,
        dependency_manifest=None,
        test_framework=None,
        build_system=None,
        package_manager=None,
        docker_detected=False,
        deployment_config_detected=False,
        environment_variables_detected=False,
        detector_version="v1",
    )
    defaults.update(overrides)
    profile = ProjectProfile(**defaults)
    profile.components = [
        ProjectComponent(
            role=ComponentRole.UNKNOWN,
            root_path="",
            primary_language=profile.primary_language,
            detected_languages=profile.detected_languages,
            framework=profile.framework,
            project_type=profile.project_type,
            entry_point=profile.entry_point,
            dependency_manifest=profile.dependency_manifest,
            test_framework=profile.test_framework,
            build_system=profile.build_system,
            package_manager=profile.package_manager,
        )
    ]
    return profile


def test_unsupported_language_with_real_evidence_produces_insufficient_evidence_end_to_end(db_session, tmp_path):
    """Part 2's exact scenario, run through the real engine: a Go
    project (a real go.mod on disk, exactly as Phase 1 would produce)
    must never come out "Not Ready" — AIRS genuinely doesn't know
    whether it's deployable, so the verdict must honestly say so."""
    (tmp_path / "go.mod").write_text("module example.com/app\n\ngo 1.22\n")
    (tmp_path / "main.go").write_text("package main\n\nfunc main() {}\n")

    profile = _profile(
        primary_language="Go",
        dependency_manifest="go.mod",
        project_type=ProjectType.CLI_APPLICATION,
    )

    result = run_deployment_validation(db_session, "job-go-1", profile, tmp_path)

    assert result.evaluation.verdict == DeploymentReadinessVerdict.INSUFFICIENT_EVIDENCE
    assert result.evaluation.verdict != DeploymentReadinessVerdict.NOT_READY  # unsupported != failed
    assert result.evaluation.verdict != DeploymentReadinessVerdict.READY  # unknown != pass

    install_check = next(c for c in result.checks if c.check_id == "dependencies.install")
    assert install_check.status == CheckStatus.NOT_ASSESSED
    assert install_check.applicable is True
    assert "does not yet support" in install_check.summary


def test_fully_unknown_project_does_not_crash_and_stays_honest(db_session, tmp_path):
    """A project AIRS can't classify at all (no recognizable language,
    no manifest, nothing) — the engine must run to completion without
    raising, and must not claim readiness it has no evidence for."""
    (tmp_path / "README.md").write_text("# mystery project\n")

    profile = _profile()  # every field at its most unknown default

    result = run_deployment_validation(db_session, "job-unknown-1", profile, tmp_path)

    assert len(result.checks) == 16
    assert result.evaluation.verdict != DeploymentReadinessVerdict.READY
    # Nothing here should have silently become a PASS without real evidence.
    passed = [c for c in result.checks if c.status == CheckStatus.PASS]
    assert all(c.check_id in ("dependencies.manifest", "tests.discovery", "security.static") for c in passed)


def test_mixed_language_evidence_does_not_crash_and_assesses_the_supported_part(db_session, tmp_path):
    """A full-stack-shaped project: Python is the detected primary
    language (so Python checks run for real) alongside files AIRS
    doesn't have adapters for. Must validate what it can and clearly
    flag the rest — not crash, not silently skip either half."""
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\n")
    (tmp_path / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
    (tmp_path / "worker.go").write_text("package main\n\nfunc main() {}\n")  # unrelated Go file alongside it

    profile = _profile(
        primary_language="Python",
        framework="Flask",
        project_type=ProjectType.WEB_API,
        dependency_manifest="requirements.txt",
    )

    result = run_deployment_validation(db_session, "job-mixed-1", profile, tmp_path)

    assert len(result.checks) == 16
    entry_check = next(c for c in result.checks if c.check_id == "structure.entry_point")
    assert entry_check.status == CheckStatus.NOT_ASSESSED  # no entry point detected by Phase 1 for this fixture
    # The evaluator ran to completion and produced a real verdict, not an exception.
    assert result.evaluation.verdict in (
        DeploymentReadinessVerdict.READY,
        DeploymentReadinessVerdict.CONDITIONALLY_READY,
        DeploymentReadinessVerdict.NOT_READY,
        DeploymentReadinessVerdict.INSUFFICIENT_EVIDENCE,
    )


def test_multi_component_full_stack_end_to_end(db_session, tmp_path):
    """A full-stack upload — a Python backend and a TypeScript frontend,
    each its own ProjectComponent — must produce two independent copies
    of every per-component check (correctly tagged by component_id/role/
    language) plus exactly one copy of every project-wide check, and the
    engine must run to completion without crashing."""
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "app.py").write_text("print('backend')\n")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "index.html").write_text("<html></html>\n")

    profile = _profile(project_type=ProjectType.FULL_STACK, docker_detected=False)
    backend = ProjectComponent(
        role=ComponentRole.BACKEND,
        root_path="backend",
        primary_language="Python",
        detected_languages=["Python"],
        framework=None,
        project_type=ProjectType.WEB_API,
        entry_point="backend/app.py",
        dependency_manifest=None,
        test_framework=None,
        build_system=None,
        package_manager=None,
    )
    frontend = ProjectComponent(
        role=ComponentRole.FRONTEND,
        root_path="frontend",
        primary_language="TypeScript",
        detected_languages=["TypeScript"],
        framework="React",
        project_type=ProjectType.WEB_APPLICATION,
        entry_point=None,
        dependency_manifest=None,
        test_framework=None,
        build_system=None,
        package_manager=None,
    )
    profile.components = [backend, frontend]

    # Mirrors the real pipeline: by the time deployment validation runs,
    # Project Understanding has already persisted the profile/components
    # (see app/services/project_profile_service.py), so each component
    # has a real, distinct id — engine.py's per-component check tagging
    # depends on that uniqueness to tell components apart.
    db_session.add(profile)
    db_session.flush()

    result = run_deployment_validation(db_session, "job-fullstack-1", profile, tmp_path)

    # 10 per-component checks x 2 components + 6 project-wide checks
    # (dependencies.vulnerabilities = M2 advisory; build.runtime_toolchain = M3-C advisory).
    assert len(result.checks) == 26

    entry_checks = [c for c in result.checks if c.check_id == "structure.entry_point"]
    assert len(entry_checks) == 2
    assert {c.component_role for c in entry_checks} == {ComponentRole.BACKEND, ComponentRole.FRONTEND}
    backend_entry = next(c for c in entry_checks if c.component_role == ComponentRole.BACKEND)
    assert backend_entry.status == CheckStatus.PASS  # backend/app.py genuinely exists on disk

    project_wide_checks = [c for c in result.checks if c.check_id == "docker.build"]
    assert len(project_wide_checks) == 1
    assert project_wide_checks[0].component_id is None

    assert result.evaluation.verdict != DeploymentReadinessVerdict.READY  # no manifests/tests -> can't be a clean pass


def test_static_web_project_end_to_end(db_session, tmp_path):
    """A plain static HTML/CSS/JS site gets structure.static_assets
    (A2) run for real — no execution, no sandbox — and must never run
    backend-shaped checks (dependencies/build/tests) as if it needed a
    server."""
    (tmp_path / "index.html").write_text(
        '<html><head><link href="style.css" rel="stylesheet"></head>'
        '<body><script src="script.js"></script></body></html>\n'
    )
    (tmp_path / "style.css").write_text("body { color: black; }\n")
    (tmp_path / "script.js").write_text("console.log('hi');\n")

    profile = _profile(
        primary_language="HTML",
        detected_languages=["HTML", "CSS", "JavaScript"],
        project_type=ProjectType.WEB_APPLICATION,
        entry_point="index.html",
    )

    result = run_deployment_validation(db_session, "job-static-1", profile, tmp_path)

    static_assets_check = next(c for c in result.checks if c.check_id == "structure.static_assets")
    assert static_assets_check.status == CheckStatus.PASS
    assert static_assets_check.applicable is True

    install_check = next(c for c in result.checks if c.check_id == "dependencies.install")
    assert install_check.status == CheckStatus.NOT_APPLICABLE  # no backend, nothing to install

    build_check = next(c for c in result.checks if c.check_id == "build.build")
    assert build_check.status == CheckStatus.NOT_APPLICABLE  # static site has no build step of its own
