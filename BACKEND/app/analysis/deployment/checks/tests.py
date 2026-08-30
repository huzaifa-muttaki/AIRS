"""
D1 — TEST_DISCOVERY: always a conclusive, executed check — either
Project Understanding found a test framework or it confirmed none.
"No tests detected" is real evidence, not a skipped check.

D2 — TEST_EXECUTION: runs the actual test suite for a small, safe set
of frameworks (pytest, unittest, jest, vitest, junit) inside a
disposable CommandWorkspace scoped to this component's own
subdirectory, dependencies installed first as a prerequisite (same
pattern as build.py). Anything else detected but not safely runnable
stays NOT_ASSESSED — never silently treated as passing, and never
guessed at.
"""

import re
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

_SUPPORTED_FRAMEWORKS = {"pytest", "unittest", "jest", "vitest", "junit"}


def run_discovery_check(plan: PlannedCheck, component: ProjectComponent) -> CheckResult:
    started = datetime.now(timezone.utc)
    found = component.test_framework is not None
    return build_result(
        plan,
        status=CheckStatus.PASS,
        summary=(
            f"Test discovery completed — test framework '{component.test_framework}' detected."
            if found
            else "Test discovery completed — no test framework detected for this component."
        ),
        evidence={"testFramework": component.test_framework, "found": found},
        started_at=started,
    )


# Best-effort pass/fail counts from common test runner output — evidence
# only, never used to override the real exit code for status.
_PYTEST_SUMMARY_RE = re.compile(r"(\d+) passed(?:, (\d+) failed)?")


def _parse_test_counts(stdout: str) -> dict:
    match = _PYTEST_SUMMARY_RE.search(stdout)
    if not match:
        return {}
    passed = int(match.group(1))
    failed = int(match.group(2)) if match.group(2) else 0
    return {"testsRun": passed + failed, "testsFailed": failed}


def run_execution_check(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if component.test_framework not in _SUPPORTED_FRAMEWORKS:
        return not_assessed_result(
            plan, f"No safe execution command exists for test framework '{component.test_framework}'."
        )

    adapter = get_adapter(component.primary_language)
    if adapter is None:
        return not_assessed_result(plan, f"AIRS does not yet support executing tests for '{component.primary_language}'.")

    image = image_for_language(component.primary_language)
    if image is None:
        return not_assessed_result(plan, f"No supported sandbox image for language '{component.primary_language}'.")

    component_path = component_root_path(component, project_path)
    command = adapter.test_command(component, component_path)
    if command is None:
        return not_assessed_result(plan, "No safe test invocation could be determined for this project.")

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
                        summary="Tests could not be executed — dependency installation (a prerequisite) did not succeed.",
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
            summary="Tests could not be executed — sandbox workspace failed to start.",
            evidence={"error": truncate_text(str(exc))},
            started_at=started,
        )

    if result.timed_out:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="Test execution did not complete within the time limit.",
            evidence={"command": result.command, "timed_out": True},
            started_at=started,
        )

    counts = _parse_test_counts(result.stdout)
    evidence = {
        "command": result.command,
        "exitCode": result.exit_code,
        "durationMs": result.duration_ms,
        "stderr": truncate_text(result.stderr),
        **counts,
    }
    if result.exit_code == 0:
        summary = "Tests executed successfully" + (f" ({counts['testsRun']} tests)." if counts else ".")
    else:
        summary = "One or more tests failed" + (f" ({counts.get('testsFailed', '?')} failed)." if counts else ".")

    return build_result(
        plan,
        status=CheckStatus.PASS if result.exit_code == 0 else CheckStatus.FAIL,
        summary=summary,
        evidence=evidence,
        started_at=started,
    )
