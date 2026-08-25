"""
G1 — DOCKERFILE_VALIDATION and G2 — CONTAINER_STARTUP: deliberately do
NOT build/start a second Docker image. The existing pipeline
(app/worker/tasks.py's sandbox_execution_task, dispatched long before
deployment validation runs for the same job) already built the image
and started the container, persisting the real evidence as
AnalysisResult rows. This module re-reads and re-interprets that
evidence — one Docker build per job, not two.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.analysis.deployment.contracts import CheckResult, PlannedCheck, build_result, not_applicable_result, not_assessed_result
from app.models.analysis_result import AnalysisResult
from app.models.enums import CheckStatus, PipelineStage

_BUILD_STATUS_MAP = {
    "ok": CheckStatus.PASS,
    "error": CheckStatus.FAIL,
    "skipped": CheckStatus.NOT_APPLICABLE,
}
_RUN_STATUS_MAP = {
    "ok": CheckStatus.PASS,
    "crashed": CheckStatus.FAIL,
    "unhealthy": CheckStatus.FAIL,
    "error": CheckStatus.FAIL,
}


def _get_tool_result(db: Session, job_id: str, tool_name: str) -> AnalysisResult | None:
    return (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.SANDBOX_EXECUTION,
            AnalysisResult.tool_name == tool_name,
        )
        .first()
    )


def run_build_check(plan: PlannedCheck, db: Session, job_id: str) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    result = _get_tool_result(db, job_id, "docker_build")
    if result is None:
        return not_assessed_result(plan, "The existing pipeline's Sandbox Execution stage has not produced a build result yet.")

    started = datetime.now(timezone.utc)
    status = _BUILD_STATUS_MAP.get(result.status, CheckStatus.NOT_ASSESSED)
    raw = result.raw_output or {}

    if status == CheckStatus.NOT_APPLICABLE:
        # The plan already said Docker was detected — a build-time
        # "skipped" (e.g. compose-only) means the Dockerfile path
        # ultimately wasn't usable, which is itself a real, reportable
        # gap, not silently equivalent to "no Docker at all".
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary=raw.get("reason") or "Docker build was skipped by the existing pipeline.",
            evidence={"reason": raw.get("reason")},
            started_at=started,
        )

    return build_result(
        plan,
        status=status,
        summary=(
            f"Docker image built successfully (image {raw.get('image_id', '')[:19]})."
            if status == CheckStatus.PASS
            else f"Docker build failed: {raw.get('reason') or 'unknown error'}."
        ),
        evidence={
            "imageId": raw.get("image_id"),
            "exposedPort": raw.get("exposed_port"),
            "reason": raw.get("reason"),
        },
        started_at=started,
    )


def run_container_startup_check(plan: PlannedCheck, db: Session, job_id: str, build_check: CheckResult) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    if build_check.status != CheckStatus.PASS:
        return not_applicable_result(plan, "No Docker image was successfully built to start a container from.")

    result = _get_tool_result(db, job_id, "docker_run")
    started = datetime.now(timezone.utc)
    if result is None:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary="An image was built, but no container startup result is available from the existing pipeline.",
            evidence={},
            started_at=started,
        )

    status = _RUN_STATUS_MAP.get(result.status, CheckStatus.NOT_ASSESSED)
    raw = result.raw_output or {}

    return build_result(
        plan,
        status=status,
        summary=(
            f"Container started and became healthy on port {raw.get('host_port')}."
            if status == CheckStatus.PASS
            else f"Container did not start successfully ({result.status}): {raw.get('reason') or 'no reason recorded'}."
        ),
        evidence={
            "hostPort": raw.get("host_port"),
            "containerPort": raw.get("container_port"),
            "exitCode": raw.get("exit_code"),
            "reason": raw.get("reason"),
        },
        started_at=started,
    )
