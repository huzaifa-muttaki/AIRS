"""
M3 — real end-to-end runs inside an actual sandbox container (no mocks),
covering the build paths M3-A / M3-B / M3-C changed. Auto-skipped when
Docker is unavailable so it never blocks the hermetic suite.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.analysis.deployment.checks import build as build_check
from app.analysis.deployment.checks import toolchain as toolchain_check
from app.analysis.deployment.contracts import PlannedCheck
from app.models.enums import CheckCategory, CheckStatus, ComponentRole
from app.models.project_component import ProjectComponent


def _docker_available() -> bool:
    try:
        from app.analysis.sandbox.docker_client import get_docker_client

        get_docker_client().ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker not available for a real sandbox run")


def _w(tmp_path, name, content):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def _plan(check_id, category=CheckCategory.BUILD, applicable=True, advisory=False):
    return PlannedCheck(check_id=check_id, category=category, applicable=applicable, reason="e2e",
                        blocking=applicable and not advisory, advisory=advisory)


def _component(**kw):
    d = dict(role=ComponentRole.BACKEND, root_path="", primary_language="TypeScript",
             detected_languages=["TypeScript"], framework=None, project_type=None, entry_point="dist/index.js",
             dependency_manifest="package.json", test_framework=None, build_system="tsc", package_manager="npm")
    d.update(kw)
    return ProjectComponent(**d)


def test_m3a_ts_node_tsc_build_runs_and_passes(tmp_path):
    """M3-A + M3-B: a TypeScript Node service whose build is `tsc` gets
    a real build check (not NOT_APPLICABLE) and it PASSES."""
    _w(tmp_path, "package.json",
       '{"name":"svc","scripts":{"build":"tsc"},"devDependencies":{"typescript":"^5.4.5"}}')
    _w(tmp_path, "tsconfig.json", '{"compilerOptions":{"outDir":"dist","strict":true}}')
    _w(tmp_path, "src/index.ts", "export const greet = (n: string): string => `hi ${n}`\n")

    result = build_check.run(_plan("build.build"), _component(), tmp_path)
    assert result.status == CheckStatus.PASS, result.summary


def test_m3a_ts_node_tsc_build_fails_on_type_error(tmp_path):
    _w(tmp_path, "package.json",
       '{"name":"svc","scripts":{"build":"tsc"},"devDependencies":{"typescript":"^5.4.5"}}')
    _w(tmp_path, "tsconfig.json", '{"compilerOptions":{"outDir":"dist","strict":true}}')
    _w(tmp_path, "src/index.ts", "const n: number = 'not a number'\nexport default n\n")

    result = build_check.run(_plan("build.build"), _component(), tmp_path)
    assert result.status == CheckStatus.FAIL


def test_m3_regression_healthy_flask_full_engine_is_not_a_hard_fail(db_session, tmp_path):
    """Regression gate: a healthy Flask app (no Dockerfile) run through
    the REAL DeploymentValidationEngine must not come out NOT_READY or
    INSUFFICIENT_EVIDENCE — its build is N/A, its startup is real."""
    from app.analysis.deployment.engine import run_deployment_validation
    from app.models.enums import DeploymentReadinessVerdict, ProjectType
    from app.models.project_profile import ProjectProfile

    _w(tmp_path, "requirements.txt", "flask==3.0.3\n")
    _w(tmp_path, "app.py",
       "from flask import Flask\napp = Flask(__name__)\n\n@app.route('/')\ndef home():\n    return 'ok'\n\n"
       "if __name__ == '__main__':\n    import os\n    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8000)))\n")

    profile = ProjectProfile(
        project_id="p-flask", primary_language="Python", detected_languages=["Python"], framework="Flask",
        project_type=ProjectType.WEB_API, entry_point="app.py", dependency_manifest="requirements.txt",
        test_framework=None, build_system=None, package_manager=None, docker_detected=False,
        deployment_config_detected=False, environment_variables_detected=False, detector_version="v1",
    )
    profile.components = [ProjectComponent(
        role=ComponentRole.BACKEND, root_path="", primary_language="Python", detected_languages=["Python"],
        framework="Flask", project_type=ProjectType.WEB_API, entry_point="app.py",
        dependency_manifest="requirements.txt", test_framework=None, build_system=None, package_manager=None,
        start_command="python app.py",
    )]
    db_session.add(profile)
    db_session.flush()

    result = run_deployment_validation(db_session, "job-flask-e2e", profile, tmp_path)
    assert result.evaluation.verdict in (
        DeploymentReadinessVerdict.READY,
        DeploymentReadinessVerdict.CONDITIONALLY_READY,
    ), f"{result.evaluation.verdict}: {result.evaluation.reason}"
    startup = next(c for c in result.checks if c.check_id == "startup.startup")
    assert startup.status == CheckStatus.PASS, startup.summary

    # M4: the language-neutral readiness score, computed from THIS real
    # matrix. Healthy Flask → a real number, runtime measured and high.
    from app.analysis.deployment.readiness_score import compute_readiness_score

    rs = compute_readiness_score(result.checks, static_outcomes=["analyzed"], static_finding_density=0.0)
    assert rs.state == "scored", rs.reason
    assert rs.score >= 70, f"score={rs.score} dims={[(d.key, d.value, d.state) for d in rs.dimensions]}"
    runtime = next(d for d in rs.dimensions if d.key == "runtime")
    assert runtime.state == "measured" and runtime.value == 100


def test_m3c_toolchain_shortfall_against_real_sandbox(tmp_path):
    """M3-C: a project targeting a Java version newer than the sandbox
    provides is reported as a real (advisory) shortfall."""
    _w(tmp_path, "pom.xml",
       "<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>a</artifactId>"
       "<version>1</version><properties><maven.compiler.release>99</maven.compiler.release></properties></project>")
    c = ProjectComponent(role=ComponentRole.BACKEND, root_path="", primary_language="Java",
                         detected_languages=["Java"], framework=None, project_type=None,
                         dependency_manifest="pom.xml", test_framework=None, build_system="maven", package_manager=None)
    r = toolchain_check.run(_plan("build.runtime_toolchain", advisory=True), c, tmp_path)
    assert r.status == CheckStatus.FAIL
    assert r.advisory is True
    assert "Required Java version is unavailable" in r.summary
