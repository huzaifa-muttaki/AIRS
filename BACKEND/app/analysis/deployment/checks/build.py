"""
C1 — BUILD: runs the detected build system's build command inside a
disposable CommandWorkspace, scoped to this component's own
subdirectory. Dependencies are installed first, inside the SAME
workspace, purely as a prerequisite step — if that install fails, the
build itself is reported NOT_ASSESSED (AIRS never got to actually
attempt the build), never FAIL (which would conflate "the project's
build is broken" with "we couldn't even try").

C2 — TYPECHECK: TypeScript-only in this phase (`tsc --noEmit`) — a
real, distinct signal from "did the build succeed" (a build can
succeed via transpilation alone while still having real type errors,
depending on the project's tooling). Applicable only when a
tsconfig.json is present; NOT_APPLICABLE otherwise, never invented for
languages with no type-checking concept of their own (Java's
"typecheck" IS its compile step, already covered by C1).

No build command is invented for a plain Python script/API — see
app/analysis/deployment/plan.py's _build_applicability() for exactly
when either check is even applicable.
"""

from datetime import datetime, timezone
from pathlib import Path

from app.analysis.deployment.adapters import get_adapter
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
from app.models.enums import CheckStatus
from app.models.project_component import ProjectComponent

settings = get_settings()


def run(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    adapter = get_adapter(component.primary_language)
    if adapter is None:
        return not_assessed_result(plan, f"AIRS does not yet support executing a build for '{component.primary_language}'.")

    image = image_for_language(component.primary_language)
    if image is None:
        return not_assessed_result(plan, f"No supported sandbox image for language '{component.primary_language}'.")

    component_path = component_root_path(component, project_path)
    build_commands = adapter.build_commands(component, component_path)
    if not build_commands:
        return not_assessed_result(plan, "No safe, non-guessed build command could be determined for this project.")

    started = datetime.now(timezone.utc)
    try:
        with CommandWorkspace(image, component_path) as workspace:
            install_cmd = adapter.install_command(component)
            if install_cmd is not None:
                install_result = workspace.run(install_cmd)
                if install_result.timed_out or install_result.exit_code != 0:
                    return build_result(
                        plan,
                        status=CheckStatus.NOT_ASSESSED,
                        summary="Build could not be attempted — dependency installation (a prerequisite) did not succeed.",
                        evidence={
                            "prerequisiteCommand": install_result.command,
                            "prerequisiteExitCode": install_result.exit_code,
                            "prerequisiteTimedOut": install_result.timed_out,
                        },
                        started_at=started,
                    )

            last_result = None
            for command in build_commands:
                last_result = workspace.run(command, timeout_seconds=settings.deployment_validation_build_timeout_seconds)
                if last_result.timed_out or last_result.exit_code != 0:
                    break
    except WorkspaceStartError as exc:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Build could not be attempted — sandbox workspace failed to start.",
            evidence={"error": truncate_text(str(exc))},
            started_at=started,
        )

    if last_result.timed_out:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Build did not complete within the time limit.",
            evidence={"command": last_result.command, "timed_out": True},
            started_at=started,
        )

    return build_result(
        plan,
        status=CheckStatus.PASS if last_result.exit_code == 0 else CheckStatus.FAIL,
        summary=(
            f"Build completed successfully ({last_result.duration_ms} ms)."
            if last_result.exit_code == 0
            else f"Build failed (exit code {last_result.exit_code})."
        ),
        evidence={
            "command": last_result.command,
            "exitCode": last_result.exit_code,
            "durationMs": last_result.duration_ms,
            "stderr": truncate_text(last_result.stderr),
        },
        started_at=started,
    )


def run_typecheck(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    adapter = get_adapter(component.primary_language)
    if adapter is None:
        return not_assessed_result(plan, f"AIRS does not yet support type-checking for '{component.primary_language}'.")

    image = image_for_language(component.primary_language)
    if image is None:
        return not_assessed_result(plan, f"No supported sandbox image for language '{component.primary_language}'.")

    component_path = component_root_path(component, project_path)
    command = adapter.typecheck_command(component, component_path)
    if command is None:
        return not_applicable_result(plan, "No tsconfig.json found — nothing to type-check for this component.")

    started = datetime.now(timezone.utc)
    try:
        with CommandWorkspace(image, component_path) as workspace:
            install_cmd = adapter.install_command(component)
            if install_cmd is not None:
                install_result = workspace.run(install_cmd)
                if install_result.timed_out or install_result.exit_code != 0:
                    return build_result(
                        plan,
                        status=CheckStatus.NOT_ASSESSED,
                        summary="Type-checking could not be attempted — dependency installation (a prerequisite) did not succeed.",
                        evidence={
                            "prerequisiteCommand": install_result.command,
                            "prerequisiteExitCode": install_result.exit_code,
                            "prerequisiteTimedOut": install_result.timed_out,
                        },
                        started_at=started,
                    )

            result = workspace.run(command, timeout_seconds=settings.deployment_validation_build_timeout_seconds)
    except WorkspaceStartError as exc:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Type-checking could not be attempted — sandbox workspace failed to start.",
            evidence={"error": truncate_text(str(exc))},
            started_at=started,
        )

    if result.timed_out:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Type-checking did not complete within the time limit.",
            evidence={"command": result.command, "timed_out": True},
            started_at=started,
        )

    return build_result(
        plan,
        status=CheckStatus.PASS if result.exit_code == 0 else CheckStatus.FAIL,
        summary=(
            "Type-checking passed with no errors."
            if result.exit_code == 0
            else f"Type-checking found errors (exit code {result.exit_code})."
        ),
        evidence={
            "command": result.command,
            "exitCode": result.exit_code,
            "durationMs": result.duration_ms,
            "stderr": truncate_text(result.stderr) or truncate_text(result.stdout),
        },
        started_at=started,
    )
