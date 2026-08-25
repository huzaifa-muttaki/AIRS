"""
B1 — DEPENDENCY_MANIFEST: does the detected manifest actually exist?
Existence only — never claims dependencies are "healthy" from this
alone (that's exactly what B2 is for).

B2 — DEPENDENCY_INSTALL: attempts real installation/resolution inside
a disposable CommandWorkspace (app/analysis/sandbox/command_runner.py),
scoped to this component's own subdirectory. Only languages with a
registered LanguageAdapter (app/analysis/deployment/adapters.py) get a
real attempt — anything else (Pipfile, poetry without a lock,
unsupported languages) is NOT_ASSESSED, never silently skipped as if
it didn't matter.
"""

import json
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
from app.models.enums import CheckStatus
from app.models.project_component import ProjectComponent


def run_manifest_check(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if component.dependency_manifest is None:
        return not_assessed_result(plan, "No dependency manifest was detected for this component.")

    started = datetime.now(timezone.utc)
    resolved = project_path / component.dependency_manifest
    exists = resolved.is_file()

    return build_result(
        plan,
        status=CheckStatus.PASS if exists else CheckStatus.FAIL,
        summary=(
            f"Dependency manifest '{component.dependency_manifest}' exists."
            if exists
            else f"Dependency manifest '{component.dependency_manifest}' was detected but is no longer present."
        ),
        evidence={"manifest": component.dependency_manifest, "exists": exists},
        started_at=started,
    )


def _is_empty_requirements_txt(text: str) -> bool:
    return not any(line.strip() and not line.strip().startswith("#") for line in text.splitlines())


def _is_empty_package_json(text: str) -> bool:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return False
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    return len(deps) == 0


def run_install_check(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    manifest_path = project_path / component.dependency_manifest
    if not manifest_path.is_file():
        return not_assessed_result(plan, f"Dependency manifest '{component.dependency_manifest}' is not present to install from.")

    manifest_text = manifest_path.read_text(encoding="utf-8", errors="ignore")
    if manifest_path.name == "requirements.txt" and _is_empty_requirements_txt(manifest_text):
        return not_applicable_result(plan, "requirements.txt declares no external dependencies.")
    if manifest_path.name == "package.json" and _is_empty_package_json(manifest_text):
        return not_applicable_result(plan, "package.json declares no external dependencies.")

    adapter = get_adapter(component.primary_language)
    if adapter is None:
        return not_assessed_result(
            plan, f"AIRS does not yet support executing dependency installation for '{component.primary_language}'."
        )

    command = adapter.install_command(component)
    if command is None:
        # Not every supported language has a distinct "install-only"
        # step (e.g. Maven/Gradle resolve dependencies as part of any
        # real build/test task) — that's a real NOT_APPLICABLE, not a
        # gap, whenever the language itself IS supported.
        if component.primary_language in ("Java",):
            return not_applicable_result(
                plan, f"{component.build_system or 'this build system'} resolves dependencies as part of build/test — no separate install step."
            )
        return not_assessed_result(
            plan,
            f"No safe, non-guessed install command exists for manifest '{component.dependency_manifest}' "
            f"in this phase.",
        )

    image = image_for_language(component.primary_language)
    if image is None:
        return not_assessed_result(plan, f"No supported sandbox image for language '{component.primary_language}'.")

    component_path = component_root_path(component, project_path)
    started = datetime.now(timezone.utc)
    try:
        with CommandWorkspace(image, component_path) as workspace:
            result = workspace.run(command)
    except WorkspaceStartError as exc:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Dependency installation could not be attempted — sandbox workspace failed to start.",
            evidence={"command": " ".join(command), "error": truncate_text(str(exc))},
            started_at=started,
        )

    if result.timed_out:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Dependency installation did not complete within the time limit.",
            evidence={"command": result.command, "timed_out": True, "duration_ms": result.duration_ms},
            started_at=started,
        )

    return build_result(
        plan,
        status=CheckStatus.PASS if result.exit_code == 0 else CheckStatus.FAIL,
        summary=(
            f"Dependencies installed successfully ({result.duration_ms} ms)."
            if result.exit_code == 0
            else f"Dependency installation failed (exit code {result.exit_code})."
        ),
        evidence={
            "command": result.command,
            "exitCode": result.exit_code,
            "durationMs": result.duration_ms,
            "stderr": truncate_text(result.stderr),
        },
        started_at=started,
    )
