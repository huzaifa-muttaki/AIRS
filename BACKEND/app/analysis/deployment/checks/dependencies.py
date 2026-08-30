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


def run_vulnerability_check(plan: PlannedCheck, component: ProjectComponent, db, job_id: str) -> CheckResult:
    """B3 — reads the DEPENDENCY_VALIDATION stage's per-ecosystem
    `dependency-scan` rows (app/analysis/dependencies/) and reports the
    honest outcome for this component. Advisory: it is shown in full
    (counts, severities) but never downgrades the deployment verdict —
    which CVE severity blocks a given deployment is a security-policy
    call AIRS does not make. See app/analysis/deployment/plan.py."""
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    from app.models.analysis_result import AnalysisResult
    from app.models.enums import PipelineStage

    rows = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.DEPENDENCY_VALIDATION,
            AnalysisResult.tool_name == "dependency-scan",
        )
        .all()
    )
    mine = [r for r in rows if (r.raw_output or {}).get("component_id") == component.id] or (
        rows if len(component_all_ids(rows)) <= 1 else []
    )
    if not mine:
        return not_assessed_result(
            plan, "Dependency vulnerability analysis did not run for this component.", advisory=True
        )

    started = datetime.now(timezone.utc)
    totals = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    analyzed = 0
    unavailable = 0
    packages = 0
    ecos = []
    for r in mine:
        raw = r.raw_output or {}
        ecos.append({"ecosystem": raw.get("ecosystem"), "outcome": raw.get("outcome"), "detail": raw.get("detail")})
        outcome = raw.get("outcome")
        for k, v in (raw.get("severity_counts") or {}).items():
            totals[k] = totals.get(k, 0) + int(v)
        if outcome == "analyzed":
            analyzed += 1
            packages += int(raw.get("package_count", 0))
        elif outcome in ("unavailable", "insufficient_evidence", "error"):
            unavailable += 1

    total_vulns = sum(totals.values())
    evidence = {"ecosystems": ecos, "severityCounts": totals, "packagesScanned": packages}

    if analyzed == 0:
        reasons = "; ".join(f"{e['ecosystem']}: {e['detail']}" for e in ecos if e["detail"])
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary=f"Advisory: dependency vulnerability analysis could not be completed — {reasons or 'no scanner ran'}.",
            evidence=evidence,
            started_at=started,
        )
    if total_vulns == 0:
        suffix = " (some ecosystems could not be scanned)" if unavailable else ""
        return build_result(
            plan,
            status=CheckStatus.PASS,
            summary=f"Dependency vulnerability scan completed over {packages} package(s) — no known vulnerabilities{suffix}.",
            evidence=evidence,
            started_at=started,
        )
    breakdown = ", ".join(f"{n} {sev}" for sev, n in totals.items() if n)
    return build_result(
        plan,
        status=CheckStatus.FAIL,
        summary=f"Advisory: {total_vulns} known dependency vulnerability(ies) ({breakdown}). This is evidence to act on; it does not change the deployment verdict.",
        evidence=evidence,
        started_at=started,
    )


def component_all_ids(rows) -> set:
    return {(r.raw_output or {}).get("component_id") for r in rows}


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
