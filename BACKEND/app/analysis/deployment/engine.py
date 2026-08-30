"""
DeploymentValidationEngine — orchestrates the Validation Plan Generator,
the per-category check executors, and the Deployment Readiness
Evaluator. Component-scoped checks (A1/A2/B1/B2/C1/C2/D1/D2) run once
per detected ProjectComponent; project-wide checks (E1/F1/G1/G2/H1/I1)
run exactly once regardless of component count — see plan.py's own
docstring for why. This is the one function app/worker/tasks.py's
Celery task calls; everything else in app/analysis/deployment/ is a
pure, independently-testable building block this function assembles.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.analysis.deployment.checks import build as build_check
from app.analysis.deployment.checks import configuration as configuration_check
from app.analysis.deployment.checks import dependencies as dependencies_check
from app.analysis.deployment.checks import docker as docker_check
from app.analysis.deployment.checks import security as security_check
from app.analysis.deployment.checks import startup_health as startup_health_check
from app.analysis.deployment.checks import static_assets as static_assets_check
from app.analysis.deployment.checks import structure as structure_check
from app.analysis.deployment.checks import tests as tests_check
from app.analysis.deployment.checks import toolchain as toolchain_check
from app.analysis.deployment.contracts import CheckResult, component_root_path
from app.analysis.deployment.evaluator import EvaluationResult, evaluate
from app.analysis.deployment.plan import generate_plan
from app.models.project_profile import ProjectProfile

_IGNORED_DIR_NAMES = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "target"}


@dataclass
class DeploymentValidationResult:
    checks: list[CheckResult]
    evaluation: EvaluationResult


def _by_component_check(plans, check_id, component_id=None):
    return next(p for p in plans if p.check_id == check_id and p.component_id == component_id)


def _iter_component_files(component_path: Path) -> list[Path]:
    files = []
    for path in component_path.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _IGNORED_DIR_NAMES for part in path.relative_to(component_path).parts[:-1]):
            continue
        files.append(path)
    return files


def run_deployment_validation(db: Session, job_id: str, profile: ProjectProfile, project_path: Path) -> DeploymentValidationResult:
    plans = generate_plan(profile)
    checks: list[CheckResult] = []

    for component in profile.components:
        cid = component.id
        checks.append(
            structure_check.run(_by_component_check(plans, "structure.entry_point", cid), component, project_path)
        )

        component_path = component_root_path(component, project_path)
        component_files = _iter_component_files(component_path) if component_path.is_dir() else []
        checks.append(
            static_assets_check.run(
                _by_component_check(plans, "structure.static_assets", cid), project_path, component_files
            )
        )

        checks.append(
            dependencies_check.run_manifest_check(
                _by_component_check(plans, "dependencies.manifest", cid), component, project_path
            )
        )
        checks.append(
            dependencies_check.run_install_check(
                _by_component_check(plans, "dependencies.install", cid), component, project_path
            )
        )
        checks.append(
            dependencies_check.run_vulnerability_check(
                _by_component_check(plans, "dependencies.vulnerabilities", cid), component, db, job_id
            )
        )

        checks.append(
            build_check.run(_by_component_check(plans, "build.build", cid), component, project_path, db, job_id)
        )
        checks.append(
            build_check.run_typecheck(
                _by_component_check(plans, "build.typecheck", cid), component, project_path, db, job_id
            )
        )
        checks.append(
            toolchain_check.run(
                _by_component_check(plans, "build.runtime_toolchain", cid), component, project_path
            )
        )

        checks.append(tests_check.run_discovery_check(_by_component_check(plans, "tests.discovery", cid), component))
        checks.append(
            tests_check.run_execution_check(
                _by_component_check(plans, "tests.execution", cid), component, project_path
            )
        )

    # Project-wide checks — exactly once, regardless of component count.
    startup_result = startup_health_check.run_startup_check(
        _by_component_check(plans, "startup.startup"), db, job_id, profile, project_path, prior_checks=checks
    )
    checks.append(startup_result)
    checks.append(
        startup_health_check.run_health_check(
            _by_component_check(plans, "health.health_check"), db, job_id, profile, startup_result
        )
    )

    docker_build_result = docker_check.run_build_check(_by_component_check(plans, "docker.build"), db, job_id)
    checks.append(docker_build_result)
    checks.append(
        docker_check.run_container_startup_check(
            _by_component_check(plans, "docker.container_startup"), db, job_id, docker_build_result
        )
    )

    checks.append(security_check.run(_by_component_check(plans, "security.static"), db, job_id))
    checks.append(
        configuration_check.run(_by_component_check(plans, "configuration.environment"), profile, project_path)
    )

    evaluation = evaluate(checks)
    return DeploymentValidationResult(checks=checks, evaluation=evaluation)
