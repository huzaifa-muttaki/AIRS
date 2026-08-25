"""
E1 — STARTUP and F1 — HEALTH_CHECK.

Per the approved Phase 2 v1 scope: only the Docker path is ever
answered with real evidence. A non-Docker project's startup strategy
would require AIRS to synthesize a runtime environment it wasn't given
(no Dockerfile to build) — explicitly not done in this phase (see
app/analysis/deployment/plan.py and the Phase 2 assessment). Those
checks are NOT_ASSESSED, not skipped and not guessed at.

For the Docker path, this reuses the exact same docker_run evidence
G2 (checks/docker.py) does — SandboxRunner.start() already performed
an HTTP liveness check as part of confirming "ok" status (see
app/analysis/sandbox/runner.py's _wait_for_health). No second request
is made: by the time deployment validation runs, the existing
pipeline's runtime_analysis_task has already torn the container down.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.analysis.deployment.checks.docker import _get_tool_result
from app.analysis.deployment.contracts import CheckResult, PlannedCheck, build_result, not_applicable_result, not_assessed_result
from app.models.enums import CheckStatus
from app.models.project_profile import ProjectProfile


def run_startup_check(plan: PlannedCheck, db: Session, job_id: str, profile: ProjectProfile) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if not profile.docker_detected:
        return not_assessed_result(
            plan,
            "No Docker deployment path was detected — AIRS does not synthesize a runtime environment for "
            "non-Dockerized projects in this phase.",
        )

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


def run_health_check(plan: PlannedCheck, db: Session, job_id: str, profile: ProjectProfile, startup_check: CheckResult) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if startup_check.status == CheckStatus.NOT_ASSESSED:
        return not_assessed_result(plan, "Application startup could not be assessed, so health could not be checked either.")
    if startup_check.status != CheckStatus.PASS:
        return not_assessed_result(plan, "Application startup did not succeed, so no health/smoke request could be made.")

    result = _get_tool_result(db, job_id, "docker_run")
    started = datetime.now(timezone.utc)
    raw = (result.raw_output or {}) if result else {}

    # SandboxRunner._wait_for_health already made a real HTTP GET to "/"
    # as part of reaching "ok" — reused here, not re-requested (the
    # container is gone by the time this task runs).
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
