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


def _reuse_java_compile_failure(plan: PlannedCheck, component: ProjectComponent, db, job_id: str | None) -> CheckResult | None:
    """Java static analysis already ran `mvn compile` / `./gradlew
    compileJava` for this job. If that FAILED, the build (`mvn package` /
    `gradle build`) cannot possibly succeed — reuse the failure as a
    real, blocking build FAIL rather than compiling again. On success we
    still run the full package/build (it does more than compile).
    Mirrors the tsc reuse in _reuse_static_tsc."""
    if db is None or job_id is None or component.primary_language != "Java":
        return None
    from app.models.analysis_result import AnalysisResult
    from app.models.enums import PipelineStage

    row = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS,
            AnalysisResult.tool_name == "java-compile",
        )
        .first()
    )
    if row is None:
        return None
    raw = row.raw_output or {}
    if raw.get("compileSucceeded") is not False:
        return None  # compiled OK (or couldn't be determined) — run the real build

    started = datetime.now(timezone.utc)
    errors = raw.get("errors", [])
    tool = raw.get("buildTool", "the build tool")
    task = raw.get("failedTask")
    cause = raw.get("likelyCause")
    if errors:
        summary = f"Build failed — {tool} compilation did not succeed ({len(errors)} compile error(s))."
    elif cause:
        summary = f"Build failed — {tool}" + (f" task {task}" if task else "") + f": {cause}"
    else:
        summary = f"Build failed — {tool}" + (f" task {task}" if task else "") + " did not succeed."
    return build_result(
        plan,
        status=CheckStatus.FAIL,
        summary=summary,
        evidence={
            "command": raw.get("config_label") or "compile",
            "exitCode": raw.get("exitCode"),
            "failedTask": task,
            "likelyCause": cause,
            "stderr": truncate_text(raw.get("detail") or ""),
            "reusedFromStaticAnalysis": True,
        },
        started_at=started,
    )


def run(
    plan: PlannedCheck, component: ProjectComponent, project_path: Path, db=None, job_id: str | None = None
) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    reused = _reuse_java_compile_failure(plan, component, db, job_id)
    if reused is not None:
        return reused

    adapter = get_adapter(component.primary_language)
    if adapter is None:
        return not_assessed_result(plan, f"AIRS does not yet support executing a build for '{component.primary_language}'.")

    image = image_for_language(component.primary_language)
    if image is None:
        return not_assessed_result(plan, f"No supported sandbox image for language '{component.primary_language}'.")

    component_path = component_root_path(component, project_path)
    build_commands = adapter.build_commands(component, component_path)
    if not build_commands:
        return not_assessed_result(
            plan,
            "No safe, non-guessed build command could be determined for this project.",
        )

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
                            "subStatus": "prerequisite_failed",
                            "prerequisiteCommand": install_result.command,
                            "prerequisiteExitCode": install_result.exit_code,
                            "prerequisiteTimedOut": install_result.timed_out,
                            "stderr": truncate_text(install_result.stderr),
                        },
                        started_at=started,
                    )

            last_result = None
            for command in build_commands:
                last_result = workspace.run(command, timeout_seconds=settings.deployment_validation_build_timeout_seconds)
                if last_result.timed_out or last_result.exit_code != 0:
                    break
    except WorkspaceStartError as exc:
        # The analysis sandbox itself could not start — AIRS could not
        # even attempt the build. "Unavailable", not a project failure.
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Build could not be attempted — the analysis sandbox was unavailable.",
            evidence={"subStatus": "unavailable", "error": truncate_text(str(exc))},
            started_at=started,
        )
    except Exception as exc:  # noqa: BLE001 — an AIRS-side crash is EXECUTION_ERROR, never a project FAIL
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Build could not be assessed — an internal error occurred while running the build.",
            evidence={"subStatus": "execution_error", "error": truncate_text(f"{type(exc).__name__}: {exc}")},
            started_at=started,
        )

    if last_result.timed_out:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Build did not complete within the time limit.",
            evidence={"subStatus": "timeout", "command": last_result.command, "timed_out": True},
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


def _reuse_static_tsc(plan: PlannedCheck, db, job_id: str) -> CheckResult | None:
    """The static-analysis stage already ran `tsc --noEmit` for this job
    (app/analysis/static/js_ts.py). Reuse its result rather than
    compiling a second time. Returns None if there's nothing to reuse."""
    if db is None or job_id is None:
        return None
    from app.models.analysis_result import AnalysisResult
    from app.models.enums import PipelineStage

    row = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS,
            AnalysisResult.tool_name == "tsc",
        )
        .first()
    )
    if row is None:
        return None

    raw = row.raw_output or {}
    started = datetime.now(timezone.utc)
    if row.status == "ok":
        errors = raw.get("errors", [])
        status = CheckStatus.PASS if not errors else CheckStatus.FAIL
        summary = (
            "Type-checking passed with no errors."
            if not errors
            else f"Type-checking found {len(errors)} error(s)."
        )
        return build_result(
            plan,
            status=status,
            summary=summary + " (reused from static analysis — tsc was not run twice)",
            evidence={"command": "npx tsc --noEmit", "errorCount": len(errors), "reusedFromStaticAnalysis": True},
            started_at=started,
        )
    if row.status == "not_applicable":
        return not_applicable_result(plan, "No tsconfig.json — nothing to type-check for this component.")
    # unavailable / error
    return build_result(
        plan,
        status=CheckStatus.NOT_ASSESSED,
        summary="Type-checking could not be assessed — " + (raw.get("analyzer_error") or "the TypeScript compiler could not be run."),
        evidence={"reusedFromStaticAnalysis": True, "analyzerError": raw.get("analyzer_error")},
        started_at=started,
    )


def run_typecheck(
    plan: PlannedCheck, component: ProjectComponent, project_path: Path, db=None, job_id: str | None = None
) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    reused = _reuse_static_tsc(plan, db, job_id)
    if reused is not None:
        return reused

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
