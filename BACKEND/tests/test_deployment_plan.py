"""
Validation Plan Generator tests — given each of Phase 1's representative
ProjectProfile shapes, assert the right checks come out applicable/not,
with a real reason. No DB, no Docker — ProjectProfile/ProjectComponent
instances are built in memory (generate_plan only reads plain
attributes). Each profile here mirrors the common single-component case:
one ProjectComponent whose fields match the profile-level rollup exactly,
same as what the real detector produces for a single-language project.
"""

from app.analysis.deployment.plan import generate_plan
from app.models.enums import ComponentRole, ProjectType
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


def _by_id(checks, check_id):
    return next(c for c in checks if c.check_id == check_id)


def test_fastapi_dockerized_with_tests_plan():
    profile = _profile(
        primary_language="Python",
        framework="FastAPI",
        project_type=ProjectType.WEB_API,
        entry_point="app/main.py",
        dependency_manifest="requirements.txt",
        test_framework="pytest",
        docker_detected=True,
    )
    checks = generate_plan(profile)

    assert _by_id(checks, "structure.entry_point").applicable is True
    assert _by_id(checks, "dependencies.install").applicable is True
    assert _by_id(checks, "build.build").applicable is False  # no build step invented for a plain Python API
    assert _by_id(checks, "tests.execution").applicable is True
    assert _by_id(checks, "startup.startup").applicable is True
    assert _by_id(checks, "health.health_check").applicable is True
    assert _by_id(checks, "docker.build").applicable is True
    assert _by_id(checks, "docker.container_startup").applicable is True
    assert _by_id(checks, "security.static").applicable is True

    # Blocking flags match the approved policy exactly.
    assert _by_id(checks, "structure.entry_point").blocking is True
    assert _by_id(checks, "dependencies.manifest").blocking is False
    assert _by_id(checks, "configuration.environment").blocking is False


def test_python_cli_no_docker_no_tests_plan():
    profile = _profile(
        primary_language="Python",
        project_type=ProjectType.CLI_APPLICATION,
        entry_point="app.py",
        dependency_manifest="requirements.txt",
        docker_detected=False,
    )
    checks = generate_plan(profile)

    assert _by_id(checks, "structure.entry_point").applicable is True
    assert _by_id(checks, "dependencies.install").applicable is True
    assert _by_id(checks, "tests.execution").applicable is False  # no test framework detected
    # A CLI has no HTTP startup to verify — NOT_APPLICABLE, not a
    # blocking NOT_ASSESSED (Phase 2: "do not turn a CLI application
    # into a failed web-service test").
    assert _by_id(checks, "startup.startup").applicable is False
    assert _by_id(checks, "health.health_check").applicable is False  # not HTTP-shaped
    assert _by_id(checks, "docker.build").applicable is False
    assert _by_id(checks, "docker.container_startup").applicable is False


def test_react_vite_build_applicable_plan():
    profile = _profile(
        primary_language="TypeScript",
        framework="React",
        project_type=ProjectType.WEB_APPLICATION,
        dependency_manifest="package.json",
        build_system="vite",
        test_framework="vitest",
    )
    checks = generate_plan(profile)

    assert _by_id(checks, "build.build").applicable is True
    assert _by_id(checks, "build.typecheck").applicable is True  # TypeScript component
    assert _by_id(checks, "tests.execution").applicable is True
    # A browser SPA (Vite, no explicit start command) has no server
    # process — "does the service stay up" and "does it answer a health
    # request" are both NOT_APPLICABLE, not checks AIRS failed to run.
    # The build check covers whether it produces a deployable artifact.
    startup = _by_id(checks, "startup.startup")
    assert startup.applicable is False
    assert "single-page app" in startup.reason
    assert _by_id(checks, "health.health_check").applicable is False


def test_vite_spa_with_explicit_start_command_stays_runnable():
    """If the detector found a real start command (a `start` script / a
    Procfile web: line), the SPA IS runnable — honour the author's
    declared way to run it rather than forcing NOT_APPLICABLE."""
    profile = _profile(
        primary_language="JavaScript",
        framework="React",
        project_type=ProjectType.WEB_APPLICATION,
        dependency_manifest="package.json",
        build_system="vite",
    )
    profile.components[0].start_command = "npm run preview"
    checks = generate_plan(profile)

    assert _by_id(checks, "startup.startup").applicable is True


def test_fullstack_spa_plus_api_keeps_startup_applicable_for_the_api():
    """A React SPA frontend + a FastAPI backend: startup still applies —
    it's the backend service that gets probed, not the SPA."""
    profile = _profile(project_type=ProjectType.FULL_STACK)
    profile.components = [
        ProjectComponent(
            role=ComponentRole.FRONTEND,
            root_path="frontend",
            primary_language="JavaScript",
            detected_languages=["JavaScript"],
            framework="React",
            project_type=ProjectType.WEB_APPLICATION,
            entry_point="frontend/src/main.jsx",
            dependency_manifest="frontend/package.json",
            test_framework=None,
            build_system="vite",
            package_manager="npm",
        ),
        ProjectComponent(
            role=ComponentRole.BACKEND,
            root_path="backend",
            primary_language="Python",
            detected_languages=["Python"],
            framework="FastAPI",
            project_type=ProjectType.WEB_API,
            entry_point="backend/app/main.py",
            dependency_manifest="backend/requirements.txt",
            test_framework=None,
            build_system=None,
            package_manager=None,
        ),
    ]
    checks = generate_plan(profile)

    assert _by_id(checks, "startup.startup").applicable is True


def test_library_package_entry_point_and_startup_not_applicable():
    profile = _profile(
        primary_language="Python",
        project_type=ProjectType.LIBRARY_PACKAGE,
        dependency_manifest="pyproject.toml",
        build_system="setuptools",
    )
    checks = generate_plan(profile)

    assert _by_id(checks, "structure.entry_point").applicable is False
    assert _by_id(checks, "startup.startup").applicable is False
    assert _by_id(checks, "health.health_check").applicable is False
    assert _by_id(checks, "build.build").applicable is True  # library with a real build backend


def test_unknown_minimal_project_plan_is_conservative():
    profile = _profile()  # every field at its most unknown default

    checks = generate_plan(profile)

    assert _by_id(checks, "structure.entry_point").applicable is False  # can't even tell if one's required
    assert _by_id(checks, "dependencies.install").applicable is False
    assert _by_id(checks, "build.build").applicable is False
    assert _by_id(checks, "build.typecheck").applicable is False
    assert _by_id(checks, "structure.static_assets").applicable is False
    assert _by_id(checks, "tests.execution").applicable is False
    assert _by_id(checks, "docker.build").applicable is False
    # Always-applicable, informational checks still run even for an
    # unknown project — discovery/security/config attempts are never
    # gated on project type being known.
    assert _by_id(checks, "dependencies.manifest").applicable is True
    assert _by_id(checks, "tests.discovery").applicable is True
    assert _by_id(checks, "security.static").applicable is True
    assert _by_id(checks, "configuration.environment").applicable is True


def test_configuration_environment_is_planned_as_advisory():
    """C-4: configuration.environment never downgrades the verdict — it's
    advisory (and therefore non-blocking) evidence."""
    checks = generate_plan(_profile(primary_language="Python", project_type=ProjectType.WEB_API))
    cfg = _by_id(checks, "configuration.environment")
    assert cfg.advisory is True
    assert cfg.blocking is False


def test_java_cli_startup_and_health_are_not_applicable():
    """C-2: a Java CLI (public static void main, no web framework) is a
    CLI_APPLICATION — startup/health don't apply, so it isn't wrongly
    stuck at INSUFFICIENT_EVIDENCE."""
    profile = _profile(
        primary_language="Java",
        project_type=ProjectType.CLI_APPLICATION,
        dependency_manifest="pom.xml",
        build_system="maven",
        entry_point="src/main/java/com/x/Cli.java",
    )
    checks = generate_plan(profile)
    assert _by_id(checks, "startup.startup").applicable is False
    assert _by_id(checks, "health.health_check").applicable is False
    assert _by_id(checks, "build.build").applicable is True


def test_every_planned_check_has_a_non_empty_reason():
    profile = _profile(primary_language="Python", project_type=ProjectType.WEB_API, docker_detected=True)
    checks = generate_plan(profile)
    # Per component: A1, A2, B1, B2, B3, C1, C2, C3, D1, D2 (10) + project-wide:
    # E1, F1, G1, G2, H1, I1 (6) = 16 for a single-component project.
    # B3 = dependencies.vulnerabilities (M2), C3 = build.runtime_toolchain (M3-C) — both advisory.
    assert len(checks) == 16
    assert all(c.reason for c in checks)


def test_detected_but_unsupported_language_is_applicable_not_excluded(tmp_path):
    """Part 2's honesty rule: a Go project with a real go.mod (Phase 1
    genuinely detects this today, see app/analysis/profile/detector.py)
    has real evidence dependency installation matters. This must stay
    `applicable=True` so the executor's NOT_ASSESSED — not a silent
    NOT_APPLICABLE exclusion — is what actually drives the verdict."""
    profile = _profile(primary_language="Go", dependency_manifest="go.mod", project_type=ProjectType.CLI_APPLICATION)
    checks = generate_plan(profile)

    install_check = _by_id(checks, "dependencies.install")
    assert install_check.applicable is True
    assert install_check.blocking is True  # still a blocking check_id -> drives INSUFFICIENT_EVIDENCE, not silence
    assert "go.mod" in install_check.reason
    assert "does not yet support" in install_check.reason


def test_detected_but_unsupported_test_framework_is_applicable_not_excluded():
    """Same principle for D2: a real (but not yet safely-runnable) test
    framework was detected — e.g. mocha, which Phase 1 can genuinely
    detect for a JS project today."""
    profile = _profile(primary_language="JavaScript", test_framework="mocha", dependency_manifest="package.json")
    checks = generate_plan(profile)

    test_check = _by_id(checks, "tests.execution")
    assert test_check.applicable is True
    assert test_check.blocking is True
    assert "mocha" in test_check.reason
    assert "does not yet support" in test_check.reason


def test_unknown_dependency_manifest_stays_not_applicable_not_not_assessed():
    """Contrast case: genuinely no manifest at all (not "unsupported
    language") legitimately stays NOT_APPLICABLE — this is a different
    situation from "we found evidence but can't act on it"."""
    profile = _profile(primary_language="Go", dependency_manifest=None)
    checks = generate_plan(profile)
    assert _by_id(checks, "dependencies.install").applicable is False


def test_java_maven_project_build_and_install_applicability():
    """Java has no distinct install-only step (Maven resolves
    dependencies as part of build/test) — plan.py still marks C1/D2
    applicable for a detected Maven build system."""
    profile = _profile(
        primary_language="Java",
        framework="Spring Boot",
        project_type=ProjectType.WEB_API,
        dependency_manifest="pom.xml",
        build_system="maven",
        test_framework="junit",
        entry_point="src/main/java/com/example/Application.java",
    )
    checks = generate_plan(profile)

    assert _by_id(checks, "build.build").applicable is True
    assert _by_id(checks, "dependencies.install").applicable is True
    assert _by_id(checks, "tests.execution").applicable is True
    assert _by_id(checks, "build.typecheck").applicable is False  # typecheck is TypeScript-only in this phase


# ---------------------------------------------------------------- M3-A: JS/TS build applicability


def test_ts_node_service_with_tsc_build_script_is_build_applicable():
    """M3-A: a TypeScript Node service whose only build tooling is
    `tsc` (no bundler config) must still get a real build check —
    detector records build_system='tsc'."""
    profile = _profile(
        primary_language="TypeScript",
        framework=None,
        project_type=ProjectType.WEB_API,
        dependency_manifest="package.json",
        build_system="tsc",
        package_manager="npm",
        entry_point="dist/index.js",
    )
    checks = generate_plan(profile)
    b = _by_id(checks, "build.build")
    assert b.applicable is True
    assert "tsc" in b.reason


def test_plain_node_service_without_build_script_is_build_not_applicable():
    """M3-A: no bundler config, no `build` script → NOT_APPLICABLE, and
    the reason must say it's not a failure."""
    profile = _profile(
        primary_language="JavaScript",
        project_type=ProjectType.WEB_API,
        dependency_manifest="package.json",
        build_system=None,
        package_manager="npm",
        entry_point="server.js",
    )
    checks = generate_plan(profile)
    b = _by_id(checks, "build.build")
    assert b.applicable is False
    assert "not a failure" in b.reason


def test_node_service_with_unrecognised_build_script_is_still_build_applicable():
    """M3-A: a real but unclassifiable build command → build_system
    'node-script' → still applicable (AIRS runs it verbatim)."""
    profile = _profile(
        primary_language="JavaScript",
        project_type=ProjectType.WEB_API,
        dependency_manifest="package.json",
        build_system="node-script",
        package_manager="pnpm",
    )
    checks = generate_plan(profile)
    assert _by_id(checks, "build.build").applicable is True


# ---------------------------------------------------------------- M3-D / M3-E: runtime semantics per component


def test_m3e_react_vite_plus_spring_boot_backend_is_the_probed_service():
    """M3-E: a React/Vite SPA + Spring Boot backend — the SPA is
    NOT startable, the backend is; the project-wide startup check must
    stay applicable (there IS a service), and each component keeps its
    own build check."""
    profile = _profile(project_type=ProjectType.FULL_STACK)
    fe = ProjectComponent(
        role=ComponentRole.FRONTEND, root_path="web", primary_language="TypeScript",
        detected_languages=["TypeScript"], framework="React", project_type=ProjectType.WEB_APPLICATION,
        entry_point=None, dependency_manifest="web/package.json", test_framework=None,
        build_system="vite", package_manager="npm",
    )
    be = ProjectComponent(
        role=ComponentRole.BACKEND, root_path="api", primary_language="Java",
        detected_languages=["Java"], framework="Spring Boot", project_type=ProjectType.WEB_API,
        entry_point="api/src/main/java/com/x/App.java", dependency_manifest="api/pom.xml",
        test_framework="junit", build_system="maven", package_manager=None,
    )
    profile.components = [fe, be]
    checks = generate_plan(profile)

    builds = [c for c in checks if c.check_id == "build.build"]
    assert len(builds) == 2 and all(b.applicable for b in builds)  # both components build
    assert _by_id(checks, "startup.startup").applicable is True  # the backend IS a service
    assert _by_id(checks, "health.health_check").applicable is True
    toolchains = [c for c in checks if c.check_id == "build.runtime_toolchain"]
    assert [t.applicable for t in toolchains] == [False, True]  # Java component only


def test_m3d_java_cli_startup_and_health_not_applicable_not_failure():
    profile = _profile(
        primary_language="Java", framework=None, project_type=ProjectType.CLI_APPLICATION,
        dependency_manifest="pom.xml", build_system="maven",
        entry_point="src/main/java/com/x/Main.java",
    )
    checks = generate_plan(profile)
    startup = _by_id(checks, "startup.startup")
    assert startup.applicable is False
    assert _by_id(checks, "health.health_check").applicable is False
    assert _by_id(checks, "build.build").applicable is True  # a CLI still builds
    assert _by_id(checks, "build.runtime_toolchain").applicable is True


def test_static_html_component_gets_static_assets_check_not_build_or_install():
    profile = _profile(primary_language="HTML", project_type=ProjectType.WEB_APPLICATION, entry_point="index.html")
    checks = generate_plan(profile)

    assert _by_id(checks, "structure.static_assets").applicable is True
    assert _by_id(checks, "build.build").applicable is False
    assert _by_id(checks, "dependencies.install").applicable is False


def test_multi_component_full_stack_plan_generates_checks_per_component():
    """A full-stack upload gets its 8 per-component checks doubled (one
    set per component), but the 6 project-wide checks stay singular —
    see plan.py's own module docstring for why."""
    profile = _profile(project_type=ProjectType.FULL_STACK, docker_detected=True)
    backend = ProjectComponent(
        role=ComponentRole.BACKEND,
        root_path="backend",
        primary_language="Python",
        detected_languages=["Python"],
        framework="FastAPI",
        project_type=ProjectType.WEB_API,
        entry_point="backend/app/main.py",
        dependency_manifest="backend/requirements.txt",
        test_framework="pytest",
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
        dependency_manifest="frontend/package.json",
        test_framework="vitest",
        build_system="vite",
        package_manager="npm",
    )
    profile.components = [backend, frontend]

    checks = generate_plan(profile)

    component_scoped_ids = {"structure.entry_point", "dependencies.install", "build.build", "tests.execution"}
    for check_id in component_scoped_ids:
        matches = [c for c in checks if c.check_id == check_id]
        assert len(matches) == 2  # one per component

    project_wide_ids = {"docker.build", "docker.container_startup", "security.static", "configuration.environment"}
    for check_id in project_wide_ids:
        matches = [c for c in checks if c.check_id == check_id]
        assert len(matches) == 1
        assert matches[0].component_id is None

    build_checks = [c for c in checks if c.check_id == "build.build"]
    roles = {c.component_role for c in build_checks}
    assert roles == {ComponentRole.BACKEND, ComponentRole.FRONTEND}
