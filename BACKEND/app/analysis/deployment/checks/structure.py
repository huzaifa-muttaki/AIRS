"""A1 — ENTRY_POINT: does the component's detected entry point actually
exist on disk right now? Re-verified against the extracted tree, not
just trusted from the persisted ProjectComponent (which could be stale
relative to a re-upload). entry_point is stored project-relative (e.g.
"backend/main.py"), so this always resolves against project_path, not
the component's own subdirectory."""

from datetime import datetime, timezone
from pathlib import Path

from app.analysis.deployment.contracts import CheckResult, PlannedCheck, build_result, not_applicable_result, not_assessed_result
from app.models.enums import CheckStatus
from app.models.project_component import ProjectComponent


def run(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if component.entry_point is None:
        return not_assessed_result(
            plan,
            "Project Understanding could not determine an entry point, but this project type requires one.",
        )

    started = datetime.now(timezone.utc)
    resolved = project_path / component.entry_point
    exists = resolved.is_file()

    return build_result(
        plan,
        status=CheckStatus.PASS if exists else CheckStatus.FAIL,
        summary=(
            f"Entry point '{component.entry_point}' exists."
            if exists
            else f"Entry point '{component.entry_point}' was detected but is no longer present in the uploaded archive."
        ),
        evidence={"resolved_path": component.entry_point, "exists": exists},
        started_at=started,
    )
