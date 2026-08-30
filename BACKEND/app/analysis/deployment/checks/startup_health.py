"""
E1 — STARTUP and F1 — HEALTH_CHECK.

Two paths produce real evidence:

* **Docker path** — reuses the exact docker_run evidence the existing
  pipeline already collected (SandboxRunner.start() performed an HTTP
  liveness check as part of reaching "ok"). No second request is made;
  the container is gone by the time deployment validation runs.

* **Non-Docker path** — AIRS installs the component's dependencies and
  runs its detected start command (adapter.start_command) inside a
  disposable CommandWorkspace, then probes localhost. A project without
  a Dockerfile now gets a real "does it start and respond" answer
  instead of a blanket NOT_ASSESSED. No start command is invented: if
  Project Understanding didn't find an entry point / start script, the
  check is honestly NOT_ASSESSED.

Never fabricates: an app that starts but doesn't answer on a common
port is NOT_ASSESSED (we lack evidence, not evidence of failure); an
app whose start command exits immediately is a real FAIL with its log
as evidence.
"""

import shlex
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.analysis.deployment.adapters import get_adapter, is_browser_spa_component
from app.analysis.deployment.checks.docker import _get_tool_result
from app.analysis.deployment.contracts import (
    CheckResult,
    PlannedCheck,
    build_result,
    component_root_path,
    not_applicable_result,
    not_assessed_result,
    truncate_text,
)
from app.analysis.sandbox.command_runner import CommandWorkspace, WorkspaceStartError, image_for_language
from app.core.config import get_settings
from app.models.enums import CheckStatus, ProjectType
from app.models.project_profile import ProjectProfile

settings = get_settings()

_HTTP_SHAPED = {ProjectType.WEB_API, ProjectType.WEB_APPLICATION, ProjectType.CONTAINERIZED_SERVICE}
_NODE_LANGUAGES = {"JavaScript", "TypeScript"}


def _runnable_component(profile: ProjectProfile):
    """The one component to try to start — an HTTP-service-shaped one, or
    one the detector produced an evidence-backed `start_command` for
    (a Procfile `web:` line, a package.json `start` script, or a real
    HTTP-listener signal). Deliberately NOT any non-library component
    with a bare entry point: AIRS does not execute an arbitrary CLI/
    worker — a CLI exiting cleanly isn't a "startup" the way a web
    service staying up is."""
    # A browser SPA (Vite/CRA/webpack, no explicit start command) is not
    # a startable service — never pick it, even in a full-stack upload
    # where the backend is the real service to probe.
    http_shaped = [
        c for c in profile.components if c.project_type in _HTTP_SHAPED and not is_browser_spa_component(c)
    ]
    if http_shaped:
        return http_shaped[0]
    with_start = [c for c in profile.components if c.start_command and c.project_type != ProjectType.LIBRARY_PACKAGE]
    return with_start[0] if with_start else None


def run_startup_check(
    plan: PlannedCheck,
    db: Session,
    job_id: str,
    profile: ProjectProfile,
    project_path: Path,
    *,
    prior_checks: list[CheckResult] | None = None,
) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if profile.docker_detected:
        return _docker_startup(plan, db, job_id)

    return _non_docker_startup(plan, profile, project_path, prior_checks or [])


def _docker_startup(plan: PlannedCheck, db: Session, job_id: str) -> CheckResult:
    result = _get_tool_result(db, job_id, "docker_run")
    started = datetime.now(timezone.utc)
    if result is None:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Docker was detected, but no container startup evidence is available from the existing pipeline.",
            evidence={},
            started_at=started,
        )

    raw = result.raw_output or {}
    status = CheckStatus.PASS if result.status == "ok" else CheckStatus.FAIL
    return build_result(
        plan,
        status=status,
        summary=(
            f"Application started on port {raw.get('host_port')}."
            if status == CheckStatus.PASS
            else f"Application did not start successfully ({result.status})."
        ),
        evidence={
            "strategy": "docker",
            "hostPort": raw.get("host_port"),
            "exitCode": raw.get("exit_code"),
            "reason": raw.get("reason"),
        },
        started_at=started,
    )


def _non_docker_startup(
    plan: PlannedCheck, profile: ProjectProfile, project_path: Path, prior_checks: list[CheckResult]
) -> CheckResult:
    component = _runnable_component(profile)
    if component is not None and component.primary_language == "Java":
        return _java_non_docker_startup(
            plan, component, component_root_path(component, project_path), prior_checks
        )
    if component is None:
        if profile.components and all(is_browser_spa_component(c) for c in profile.components):
            return not_applicable_result(
                plan,
                "Every component is a browser single-page app — its build output is static files served by a "
                "static host, with no application server to start. The build check covers deployability.",
            )
        return not_assessed_result(
            plan,
            "No Dockerfile, and no HTTP-service component to start — AIRS doesn't synthesize a runtime for "
            "a CLI or worker without a container.",
        )

    adapter = get_adapter(component.primary_language)
    image = image_for_language(component.primary_language)
    if adapter is None or image is None:
        return not_assessed_result(
            plan, f"AIRS cannot yet start a '{component.primary_language}' application without a Dockerfile."
        )

    component_path = component_root_path(component, project_path)
    # Prefer the detector's evidence-backed start command (Procfile web:,
    # package.json start script, node/python <entry> for a detected HTTP
    # service); fall back to the language adapter otherwise. A command
    # carrying shell syntax (`$PORT`, `&&`, pipes) is run through the
    # shell verbatim so it behaves the way a real Procfile runner would.
    raw_start = component.start_command
    shell_command = bool(raw_start and any(ch in raw_start for ch in ("$", "&&", "||", "|", ";", ">")))
    if raw_start and shell_command:
        start_cmd: list[str] | None = [raw_start]
    elif raw_start:
        try:
            start_cmd = shlex.split(raw_start)
        except ValueError:
            start_cmd = None
    else:
        start_cmd = None
    if not start_cmd:
        start_cmd = adapter.start_command(component, component_path)
    if not start_cmd:
        return not_assessed_result(
            plan,
            "No start command could be determined — Project Understanding didn't detect an entry point, "
            "a start script, or a Procfile web process for this component.",
        )

    probe_with = "node" if component.primary_language in _NODE_LANGUAGES else "python"
    started = datetime.now(timezone.utc)

    try:
        with CommandWorkspace(image, component_path) as workspace:
            install_cmd = adapter.install_command(component)
            if install_cmd is not None:
                install = workspace.run(install_cmd)
                if install.timed_out or install.exit_code != 0:
                    return build_result(
                        plan,
                        status=CheckStatus.NOT_ASSESSED,
                        summary="Startup could not be attempted — dependency installation (a prerequisite) did not succeed.",
                        evidence={
                            "prerequisiteCommand": install.command,
                            "prerequisiteExitCode": install.exit_code,
                            "stderr": truncate_text(install.stderr),
                        },
                        started_at=started,
                    )

            probe = workspace.start_service_and_probe(
                start_cmd,
                probe_with=probe_with,
                boot_seconds=settings.deployment_validation_startup_probe_seconds,
                shell_command=shell_command,
            )
    except WorkspaceStartError as exc:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Startup could not be attempted — sandbox workspace failed to start.",
            evidence={"error": truncate_text(str(exc))},
            started_at=started,
        )

    evidence = {
        "strategy": "non-docker",
        "command": " ".join(start_cmd),
        "port": probe.port,
        "httpStatus": probe.http_status,
        "logTail": truncate_text(probe.logs),
    }
    if probe.status == "responded":
        status, summary = CheckStatus.PASS, probe.detail
    elif probe.status == "exited_early":
        status, summary = CheckStatus.FAIL, probe.detail
    else:  # no_response / start_error
        status, summary = CheckStatus.NOT_ASSESSED, probe.detail

    return build_result(plan, status=status, summary=summary, evidence=evidence, started_at=started)


def _java_non_docker_startup(
    plan: PlannedCheck, component, component_path: Path, prior_checks: list[CheckResult]
) -> CheckResult:
    """A Java service is started from its BUILT artifact — never from
    source. Build (`mvn package` / `gradle build`), discover exactly one
    runnable JAR on the real filesystem, then `java -jar <jar>` and probe.

    Honest, never fabricated: a failed build -> NOT_ASSESSED (reused from
    build.build when it already failed, so the doomed package step isn't
    repeated); an ambiguous/absent jar -> NOT_ASSESSED; a JAR that starts
    but exits -> FAIL with its log."""
    from app.analysis.deployment.adapters import JavaAdapter

    started = datetime.now(timezone.utc)

    # Reuse: if build.build already failed for this component, the
    # package step cannot succeed — don't repeat it.
    prior_build = next(
        (
            c
            for c in prior_checks
            if c.check_id == "build.build" and c.component_id == component.id
        ),
        None,
    )
    if prior_build is not None and prior_build.status == CheckStatus.FAIL:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Startup could not be attempted — the project build did not succeed (see build.build).",
            evidence={"reusedFromBuildCheck": True, "buildSummary": prior_build.summary},
            started_at=started,
        )

    adapter = get_adapter("Java")
    image = image_for_language("Java")
    if not isinstance(adapter, JavaAdapter) or image is None:
        return not_assessed_result(plan, "AIRS cannot start a Java application without a Dockerfile in this environment.")

    build_commands = adapter.build_commands(component, component_path)
    if not build_commands:
        return not_assessed_result(
            plan,
            f"No safe build command for build system '{component.build_system}' — cannot produce a runnable artifact to start.",
        )

    try:
        with CommandWorkspace(image, component_path) as workspace:
            last = None
            for cmd in build_commands:
                last = workspace.run(cmd, timeout_seconds=settings.deployment_validation_build_timeout_seconds)
                if last.timed_out or last.exit_code != 0:
                    break
            if last is None or last.timed_out or last.exit_code != 0:
                return build_result(
                    plan,
                    status=CheckStatus.NOT_ASSESSED,
                    summary="Startup could not be attempted — packaging the project (a prerequisite) did not succeed.",
                    evidence={
                        "prerequisiteCommand": last.command if last else None,
                        "prerequisiteExitCode": last.exit_code if last else None,
                        "prerequisiteTimedOut": bool(last and last.timed_out),
                        "stderr": truncate_text(last.stderr if last else ""),
                    },
                    started_at=started,
                )

            listing = workspace.run(adapter.jar_listing_command())
            jar = JavaAdapter.pick_runnable_jar(listing.stdout or "")
            if jar is None:
                return build_result(
                    plan,
                    status=CheckStatus.NOT_ASSESSED,
                    summary=(
                        "The project built, but AIRS could not identify a single runnable JAR to start "
                        "(none found, or several ambiguous artifacts)."
                    ),
                    evidence={"jarListing": truncate_text(listing.stdout or "(none)")},
                    started_at=started,
                )

            probe = workspace.start_service_and_probe(
                ["java", "-jar", jar],
                probe_with="java",
                boot_seconds=settings.deployment_validation_startup_probe_seconds,
            )
    except WorkspaceStartError as exc:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Startup could not be attempted — sandbox workspace failed to start.",
            evidence={"error": truncate_text(str(exc))},
            started_at=started,
        )

    evidence = {
        "strategy": "non-docker",
        "command": f"java -jar {jar}",
        "port": probe.port,
        "httpStatus": probe.http_status,
        "logTail": truncate_text(probe.logs),
    }
    if probe.status == "responded":
        status, summary = CheckStatus.PASS, probe.detail
    elif probe.status == "exited_early":
        status, summary = CheckStatus.FAIL, probe.detail
    else:  # no_response / start_error
        status, summary = CheckStatus.NOT_ASSESSED, probe.detail

    return build_result(plan, status=status, summary=summary, evidence=evidence, started_at=started)


def run_health_check(
    plan: PlannedCheck, db: Session, job_id: str, profile: ProjectProfile, startup_check: CheckResult
) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if startup_check.status == CheckStatus.NOT_ASSESSED:
        return not_assessed_result(plan, "Application startup could not be assessed, so health could not be checked either.")
    if startup_check.status == CheckStatus.NOT_APPLICABLE:
        return not_assessed_result(
            plan,
            "This component has no application server to start (browser SPA), so there is no running instance "
            "to send a health request to.",
        )
    if startup_check.status != CheckStatus.PASS:
        return not_assessed_result(plan, "Application startup did not succeed, so no health/smoke request could be made.")

    started = datetime.now(timezone.utc)
    ev = startup_check.evidence or {}

    if ev.get("strategy") == "non-docker":
        # The startup probe already made a real HTTP GET to "/" and got a
        # response — that IS the smoke test. Reused, not re-requested
        # (the workspace is gone).
        return build_result(
            plan,
            status=CheckStatus.PASS,
            summary=f"Application answered HTTP {ev.get('httpStatus')} on port {ev.get('port')} during startup.",
            evidence={
                "url": "/",
                "method": "GET",
                "httpStatus": ev.get("httpStatus"),
                "explicitHealthEndpoint": False,
                "note": "Reused from the non-Docker startup probe — no separate request was made.",
            },
            started_at=started,
        )

    result = _get_tool_result(db, job_id, "docker_run")
    raw = (result.raw_output or {}) if result else {}
    return build_result(
        plan,
        status=CheckStatus.PASS,
        summary=f"Application responded on port {raw.get('host_port')} during startup health verification.",
        evidence={
            "url": "/",
            "method": "GET",
            "explicitHealthEndpoint": False,
            "note": "Reused from the existing pipeline's startup health check — no separate request was made.",
        },
        started_at=started,
    )
