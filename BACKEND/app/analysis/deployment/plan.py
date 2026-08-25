"""
Validation Plan Generator — turns a ProjectProfile (Phase 1) into the
list of checks actually relevant to this project. A1/A2/B1/B2/C1/C2/D1/
D2 are per-component (a full-stack upload's frontend and backend each
get their own copy, tagged via component_id/component_role/
component_language); E1/F1/G1/G2/H1/I1 stay project-wide exactly as
before — the existing sandbox/Docker pipeline only ever builds and
runs one image per job, so there's no per-component startup/health/
docker concept to add here without rearchitecting that pipeline, which
this phase deliberately does not do.

Deterministic, rule-based; no LLM, no universal checklist. See
app/analysis/deployment/policy.py for the blocking-severity table this
consults.
"""

from __future__ import annotations

from app.analysis.deployment.adapters import get_adapter
from app.analysis.deployment.contracts import PlannedCheck
from app.analysis.deployment.policy import is_blocking_check
from app.models.enums import CheckCategory, ProjectType
from app.models.project_component import ProjectComponent
from app.models.project_profile import ProjectProfile

_HTTP_SHAPED_TYPES = {ProjectType.WEB_API, ProjectType.WEB_APPLICATION, ProjectType.CONTAINERIZED_SERVICE}


def _check(
    check_id: str,
    category: CheckCategory,
    applicable: bool,
    reason: str,
    component: ProjectComponent | None = None,
) -> PlannedCheck:
    return PlannedCheck(
        check_id=check_id,
        category=category,
        applicable=applicable,
        reason=reason,
        blocking=applicable and is_blocking_check(check_id),
        component_id=component.id if component else None,
        component_role=component.role if component else None,
        component_language=component.primary_language if component else None,
    )


def generate_plan(profile: ProjectProfile) -> list[PlannedCheck]:
    checks: list[PlannedCheck] = []

    for component in profile.components:
        checks.extend(_generate_component_checks(component))

    # Project-wide checks — exactly one each, regardless of component
    # count, since the existing sandbox/Docker pipeline (and static
    # security analysis) only ever produces one result per job.
    checks.append(_startup_check(profile))
    checks.append(_health_check(profile))
    checks.append(_check("docker.build", CheckCategory.CONTAINER_DOCKER, profile.docker_detected, _docker_reason(profile)))
    checks.append(
        _check(
            "docker.container_startup",
            CheckCategory.CONTAINER_DOCKER,
            profile.docker_detected,
            _docker_reason(profile),
        )
    )
    checks.append(
        _check(
            "security.static",
            CheckCategory.SECURITY,
            applicable=True,
            reason="Static security analysis is attempted for every uploaded project.",
        )
    )
    checks.append(
        _check(
            "configuration.environment",
            CheckCategory.CONFIGURATION,
            applicable=True,
            reason="Environment/configuration evidence can always be reported, even when inconclusive.",
        )
    )

    return checks


def _docker_reason(profile: ProjectProfile) -> str:
    if profile.docker_detected:
        return "A Dockerfile was detected — Docker is this project's deployment path."
    return "No Dockerfile was detected — no container deployment path for this project."


def _startup_check(profile: ProjectProfile) -> PlannedCheck:
    only_library = profile.components and all(c.project_type == ProjectType.LIBRARY_PACKAGE for c in profile.components)
    if only_library:
        return _check(
            "startup.startup",
            CheckCategory.APPLICATION_STARTUP,
            applicable=False,
            reason="Every detected component is a library/package, not a runnable application.",
        )
    return _check(
        "startup.startup",
        CheckCategory.APPLICATION_STARTUP,
        applicable=True,
        reason="At least one detected component represents a potentially runnable application.",
    )


def _health_check(profile: ProjectProfile) -> PlannedCheck:
    http_shaped = any(c.project_type in _HTTP_SHAPED_TYPES for c in profile.components)
    if http_shaped:
        return _check(
            "health.health_check",
            CheckCategory.HEALTH_SMOKE_TEST,
            applicable=True,
            reason="At least one detected component is HTTP-service-shaped.",
        )
    return _check(
        "health.health_check",
        CheckCategory.HEALTH_SMOKE_TEST,
        applicable=False,
        reason="No detected component is an HTTP service.",
    )


def _generate_component_checks(component: ProjectComponent) -> list[PlannedCheck]:
    checks: list[PlannedCheck] = []

    # A1 — ENTRY_POINT
    if component.project_type == ProjectType.LIBRARY_PACKAGE:
        checks.append(
            _check(
                "structure.entry_point",
                CheckCategory.PROJECT_STRUCTURE,
                applicable=False,
                reason="Detected project type is a library/package — no single runnable entry point is expected.",
                component=component,
            )
        )
    elif component.project_type == ProjectType.UNKNOWN:
        checks.append(
            _check(
                "structure.entry_point",
                CheckCategory.PROJECT_STRUCTURE,
                applicable=False,
                reason="Project type could not be determined, so whether an entry point is required is itself unknown.",
                component=component,
            )
        )
    else:
        checks.append(
            _check(
                "structure.entry_point",
                CheckCategory.PROJECT_STRUCTURE,
                applicable=True,
                reason=f"Detected project type '{component.project_type.value}' is expected to have a runnable entry point.",
                component=component,
            )
        )

    # A2 — STATIC_ASSETS (only meaningful for a static HTML component)
    if component.primary_language == "HTML":
        checks.append(
            _check(
                "structure.static_assets",
                CheckCategory.PROJECT_STRUCTURE,
                applicable=True,
                reason="Static HTML/CSS/JS component — local asset references can be verified without execution.",
                component=component,
            )
        )
    else:
        checks.append(
            _check(
                "structure.static_assets",
                CheckCategory.PROJECT_STRUCTURE,
                applicable=False,
                reason="Not a static HTML/CSS/JS component.",
                component=component,
            )
        )

    # B1 — DEPENDENCY_MANIFEST (informational — not itself in the
    # blocking table, only B2's actual install failure is)
    checks.append(
        _check(
            "dependencies.manifest",
            CheckCategory.DEPENDENCIES,
            applicable=True,
            reason="Every component can declare external dependencies; manifest existence is always worth recording.",
            component=component,
        )
    )

    # B2 — DEPENDENCY_INSTALL
    if component.dependency_manifest is None:
        checks.append(
            _check(
                "dependencies.install",
                CheckCategory.DEPENDENCIES,
                applicable=False,
                reason="No dependency manifest was detected, so installation cannot be attempted.",
                component=component,
            )
        )
    elif get_adapter(component.primary_language) is None:
        # Real evidence a check matters (a manifest genuinely exists)
        # paired with "AIRS can't assess it" — applicable=True, NOT
        # NOT_APPLICABLE, so this honestly drives INSUFFICIENT_EVIDENCE
        # rather than being silently excluded as "doesn't apply". The
        # executor (checks/dependencies.py) reports the actual
        # NOT_ASSESSED outcome once it reaches the same adapter lookup.
        checks.append(
            _check(
                "dependencies.install",
                CheckCategory.DEPENDENCIES,
                applicable=True,
                reason=f"A {component.dependency_manifest} manifest was found, but AIRS does not yet support "
                f"executing dependency installation for primary language '{component.primary_language}'.",
                component=component,
            )
        )
    else:
        checks.append(
            _check(
                "dependencies.install",
                CheckCategory.DEPENDENCIES,
                applicable=True,
                reason=f"A {component.dependency_manifest} manifest was found for a supported language.",
                component=component,
            )
        )

    # C1 — BUILD
    build_applicable, build_reason = _build_applicability(component)
    checks.append(_check("build.build", CheckCategory.BUILD, build_applicable, build_reason, component=component))

    # C2 — TYPECHECK (TypeScript only in this phase)
    if component.primary_language == "TypeScript":
        checks.append(
            _check(
                "build.typecheck",
                CheckCategory.BUILD,
                applicable=True,
                reason="TypeScript component — a tsconfig.json (if present) can be type-checked independent of the build.",
                component=component,
            )
        )
    else:
        checks.append(
            _check(
                "build.typecheck",
                CheckCategory.BUILD,
                applicable=False,
                reason="Type-checking in this phase is only implemented for TypeScript.",
                component=component,
            )
        )

    # D1 — TEST_DISCOVERY (informational)
    checks.append(
        _check(
            "tests.discovery",
            CheckCategory.TESTS,
            applicable=True,
            reason="Test presence can always be checked, regardless of outcome.",
            component=component,
        )
    )

    # D2 — TEST_EXECUTION
    if component.test_framework is None:
        checks.append(
            _check(
                "tests.execution",
                CheckCategory.TESTS,
                applicable=False,
                reason="No test framework was detected — no test suite to execute.",
                component=component,
            )
        )
    elif component.test_framework not in ("pytest", "unittest", "jest", "vitest", "junit"):
        # Same honesty principle as dependencies.install above: a real
        # test framework was detected, so this genuinely matters for
        # this component — AIRS just can't run it yet in this phase.
        checks.append(
            _check(
                "tests.execution",
                CheckCategory.TESTS,
                applicable=True,
                reason=f"Test framework '{component.test_framework}' was detected, but AIRS does not yet "
                f"support executing it safely in this phase.",
                component=component,
            )
        )
    else:
        checks.append(
            _check(
                "tests.execution",
                CheckCategory.TESTS,
                applicable=True,
                reason=f"Detected test framework '{component.test_framework}' has a known, safe invocation.",
                component=component,
            )
        )

    return checks


def _build_applicability(component: ProjectComponent) -> tuple[bool, str]:
    if component.primary_language in ("JavaScript", "TypeScript"):
        if component.build_system in ("vite", "webpack", "next"):
            return True, f"Detected build system '{component.build_system}' implies a real build step."
        return False, "No recognized JS/TS build system (vite/webpack/next) was detected."

    if component.primary_language == "Python":
        if component.project_type == ProjectType.LIBRARY_PACKAGE and component.build_system in (
            "poetry",
            "setuptools",
        ):
            return True, f"Library package with detected build backend '{component.build_system}'."
        return (
            False,
            "Python components only get a build check when packaged as a library with a real build backend "
            "— a build command is not invented for every Python project.",
        )

    if component.primary_language == "Java":
        if component.build_system in ("maven", "gradle"):
            return True, f"Detected build system '{component.build_system}' has a known, safe build command."
        return False, "No recognized Java build system (Maven/Gradle) was detected."

    if component.primary_language == "HTML":
        return False, "A plain static HTML/CSS/JS component has no build step of its own."

    return False, f"No build strategy is defined for primary language '{component.primary_language}'."
