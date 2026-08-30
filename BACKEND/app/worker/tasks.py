"""
The validation pipeline. `run_pipeline` dispatches a Celery `chain` of
one task per pipeline stage (BACKEND_ARCHITECTURE.md §4).

Real so far: STATIC_ANALYSIS and DEPENDENCY_VALIDATION (Phase 5),
SANDBOX_EXECUTION and RUNTIME_ANALYSIS (Phase 6), SIGNAL_AGGREGATION and
DEPLOYMENT_ASSESSMENT (Phase 7), and AI_EXPLANATION (Phase 8). Signal
Aggregation (`app/analysis/signals/aggregator.py`, BACKEND_ARCHITECTURE.md
§11-§12) computes the 9 raw EngineeringSignals from what Phases 5-6
already persisted, via a versioned `ScoringProfile`
(`app/analysis/signals/scoring_profile_v1.yaml`) rather than hardcoded
weights; Deployment Assessment applies §12's hard gates and derives
`validation_status`. AI_EXPLANATION (`app/analysis/ai/`,
BACKEND_ARCHITECTURE.md §13) explains that already-computed result via
Anthropic — it never recalculates or overrides a signal, and a provider
failure never fails the job, only leaves a fallback explanation (the
product principle in §11 still holds: "None of the 11 signals are
AI-generated"). `generate_report_task` reads all of it back into the
report, including constructing the one real `AIExplanation` row (see
that task's docstring for why it, not `ai_explanation_task`, is the one
that creates it).

`health_check_task` (Phase 2) is unchanged.
"""

import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import docker.errors
import httpx
from celery import chain
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func

from app.analysis.ai.explanation_provider import (
    AIExplanationError,
    AIExplanationTimeoutError,
    ExplanationInput,
    FindingSummary,
    get_ai_explanation_provider,
)
from app.analysis.dependencies.aggregator import DependencyAggregator
from app.analysis.extraction import UnsafeArchiveError, extract_safely
from app.analysis.runtime.load_test import K6Runner
from app.analysis.runtime.resource_sampler import ResourceSampler
from app.analysis.sandbox.builder import build_image
from app.analysis.sandbox.cleanup import force_remove_container
from app.analysis.sandbox.docker_client import get_docker_client
from app.analysis.sandbox.runner import SandboxRunner
from app.analysis.signals.aggregator import (
    SignalAggregator,
    apply_gates,
    dependency_coverage_status,
    static_analysis_report_coverage,
    static_coverage_status,
)
from app.analysis.deployment.engine import run_deployment_validation
from app.analysis.profile.detector import ProjectProfileDetector
from app.analysis.signals.scoring_profile import load_scoring_profile
from app.analysis.static.base import FindingData
from app.analysis.static.orchestrator import StaticAnalysisOrchestrator
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.ai_explanation import AIExplanation
from app.models.analysis_result import AnalysisResult
from app.models.enums import (
    AIExplanationStatus,
    Effort,
    FindingCategory,
    JobStatus,
    PipelineStage,
    RiskLevel,
    Severity,
    ValidationVerdict,
)
from app.models.finding import Finding
from app.models.project_file import ProjectFile
from app.models.project_profile import ProjectProfile
from app.models.validation_job import ValidationJob
from app.models.validation_report import ValidationReport
from app.services.deployment_validation_service import DeploymentValidationService
from app.services.project_profile_service import ProjectProfileService
from app.services.storage import storage_backend
from app.services.validation_job_service import ValidationJobService
from app.worker.celery_app import celery_app

settings = get_settings()

_STUB_DETAIL: dict[PipelineStage, str] = {
    PipelineStage.REPORT_GENERATED: "Report assembled from every real pipeline stage, including the AI explanation.",
}

# Per-task time limits (BACKEND/ARCHITECTURE.md previously flagged the
# absence of these). `soft` raises SoftTimeLimitExceeded inside the task
# — caught by each stage's own handler and turned into a clean stage
# failure with an explanatory message, so a hung subprocess can never
# leave a job "running" forever. `hard` is the SIGKILL backstop.
_LIGHT_STAGE_LIMITS = dict(
    soft_time_limit=settings.pipeline_light_stage_soft_timeout_seconds,
    time_limit=settings.pipeline_light_stage_hard_timeout_seconds,
)
_HEAVY_STAGE_LIMITS = dict(
    soft_time_limit=settings.pipeline_heavy_stage_soft_timeout_seconds,
    time_limit=settings.pipeline_heavy_stage_hard_timeout_seconds,
)

_STAGE_TIMEOUT_MESSAGE = (
    "This stage exceeded its time limit and was stopped — the project may be unusually large, "
    "or a build/analysis step hung. Try a smaller upload or start a new analysis."
)


def _stage_error_message(exc: BaseException) -> str:
    """Human-readable stage error — turns Celery's opaque timeout
    exception into something a developer can act on, passes everything
    else through unchanged."""
    if isinstance(exc, SoftTimeLimitExceeded):
        return _STAGE_TIMEOUT_MESSAGE
    return str(exc)


_SANDBOX_ENV_UNAVAILABLE_DETAIL = (
    "Sandbox execution could not run — AIRS's own container environment was unavailable. "
    "Runtime evidence was not collected; the rest of the analysis is unaffected."
)


@celery_app.task(name="app.worker.tasks.health_check_task")
def health_check_task() -> dict:
    return {
        "status": "ok",
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _persist_tool_result(
    db,
    job_id: str,
    stage: PipelineStage,
    *,
    tool_name: str,
    status: str,
    raw_output: dict,
    duration_ms: int,
    findings,
    language: str | None = None,
) -> AnalysisResult:
    analysis_result = AnalysisResult(
        job_id=job_id,
        stage=stage,
        tool_name=tool_name,
        language=language,
        status=status,
        raw_output=raw_output,
        duration_ms=duration_ms,
    )
    db.add(analysis_result)
    db.flush()
    for f in findings:
        db.add(
            Finding(
                job_id=job_id,
                analysis_result_id=analysis_result.id,
                severity=f.severity,
                raw_severity=getattr(f, "raw_severity", None),
                category=f.category,
                title=f.title,
                description=f.description,
                source_tool=f.source_tool,
                rule_id=f.rule_id,
                file_path=f.file_path,
                line_number=f.line_number,
                column_number=getattr(f, "column_number", None),
                reference_url=getattr(f, "reference_url", None),
                effort=f.effort,
            )
        )
    return analysis_result


def _persist_static_analysis(db, job_id: str, result) -> None:
    """One AnalysisResult row per analyzer per language, plus one
    per-language `static-analysis` summary row carrying the honest
    StaticAnalysisOutcome — the thing every downstream consumer reads
    instead of guessing from row counts."""
    from app.analysis.static.outcomes import StaticAnalysisOutcome, outcome_to_coverage

    _summary_status = {
        StaticAnalysisOutcome.ANALYZED: "ok",
        StaticAnalysisOutcome.PARTIAL: "ok",
        StaticAnalysisOutcome.NOT_APPLICABLE: "not_applicable",
        StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE: "insufficient_evidence",
        StaticAnalysisOutcome.UNSUPPORTED: "unsupported",
    }

    for lang in result.languages:
        for run in lang.tool_runs:
            _persist_tool_result(
                db,
                job_id,
                PipelineStage.STATIC_ANALYSIS,
                tool_name=run.raw.tool_name,
                status=run.raw.status,
                language=lang.language,
                raw_output={
                    **(run.raw.raw_output or {}),
                    "language": lang.language,
                    "files_scanned": lang.files_analyzed,
                    "lines_scanned": lang.lines_analyzed,
                    "config_label": run.raw.config_label,
                    "analyzer_error": run.raw.error,
                },
                duration_ms=run.raw.duration_ms,
                findings=run.findings,
            )

        _persist_tool_result(
            db,
            job_id,
            PipelineStage.STATIC_ANALYSIS,
            tool_name="static-analysis",
            status=_summary_status[lang.outcome],
            language=lang.language,
            raw_output={
                "language": lang.language,
                "outcome": lang.outcome.value,
                "coverage": outcome_to_coverage(lang.outcome),
                "files_scanned": lang.files_analyzed,
                "lines_scanned": lang.lines_analyzed,
                "tools": [
                    {
                        "name": run.raw.tool_name,
                        "status": run.raw.status,
                        "config_label": run.raw.config_label,
                        "finding_count": len(run.findings),
                        "error": run.raw.error,
                    }
                    for run in lang.tool_runs
                ],
            },
            duration_ms=0,
            findings=[],
        )

    # Nothing recognized at all — still record an honest row so the
    # report can say "unsupported / nothing to analyze" rather than
    # showing a blank.
    if not result.languages:
        _persist_tool_result(
            db,
            job_id,
            PipelineStage.STATIC_ANALYSIS,
            tool_name="static-analysis",
            status="not_applicable",
            language=None,
            raw_output={"outcome": "not_applicable", "coverage": "no_coverage", "files_scanned": 0, "lines_scanned": 0, "tools": []},
            duration_ms=0,
            findings=[],
        )


def _static_analysis_detail(result) -> str:
    if not result.languages:
        return "0 files scanned — no analyzable source was found."
    parts = []
    for lang in result.languages:
        tools_ok = sum(1 for r in lang.tool_runs if r.raw.ran)
        parts.append(
            f"{lang.language}: {lang.outcome.value} "
            f"({lang.files_analyzed} files scanned, {len(lang.findings)} findings, "
            f"{tools_ok}/{len(lang.tool_runs)} tools ran)"
        )
    return " · ".join(parts)


def _call_with_retries(fn, *, max_attempts: int = 3):
    """A plain in-task retry loop, not Celery's `autoretry_for`. That
    decorator re-invokes the *entire* task from scratch on each retry,
    which would call ValidationJobService.fail_stage() prematurely on
    attempts 1-2 unless carefully special-cased around Celery's
    retry/on_failure machinery — untested, fragile territory for a
    single network call. This loop gets the same observable behavior
    BACKEND_ARCHITECTURE.md §4 asks for (up to 3 attempts, backoff,
    invisible to ValidationStage.status since start_stage is only
    called once) with a mechanism that's simple to reason about and
    test deterministically."""
    last_exc: httpx.HTTPError | None = None
    for attempt in range(max_attempts):
        try:
            return fn()
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt < max_attempts - 1:
                time.sleep(settings.osv_retry_backoff_seconds * (2**attempt))
    raise last_exc


def _extract_project_zip(project_file: ProjectFile, prefix: str) -> tuple[Path | None, str | None]:
    """Returns (scratch_dir, skip_detail). Exactly one is non-None: a
    scratch dir ready to scan, or a human-readable reason there was
    nothing to extract. Never raises for "nothing to scan" cases — only
    for real infrastructure errors, which the caller's own except block
    turns into a stage failure. Shared by every task that needs a real
    extracted tree (static analysis, dependency validation, sandbox,
    project profile detection) so the safe-extraction path exists in
    exactly one place."""
    if not project_file.storage_key:
        return None, "No source available to scan — GitHub projects are not cloned yet (see BACKEND_ARCHITECTURE.md)."

    zip_bytes = storage_backend.load(project_file.storage_key)
    scratch_dir = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        extract_safely(zip_bytes, scratch_dir)
    except UnsafeArchiveError as exc:
        shutil.rmtree(scratch_dir, ignore_errors=True)
        return None, f"Archive could not be scanned safely: {exc}"
    return scratch_dir, None


def _extract_project_file(job: ValidationJob, prefix: str) -> tuple[Path | None, str | None]:
    return _extract_project_zip(job.project_file, prefix)


@celery_app.task(name="app.worker.tasks.detect_project_profile_task", bind=True, **_LIGHT_STAGE_LIMITS)
def detect_project_profile_task(self, project_file_id: str) -> str | None:
    """Project Understanding layer — dispatched once, right after a zip
    upload (app/api/projects.py), independent of and before any
    ValidationJob/pipeline run. Deliberately not a PipelineStage: it
    describes the project itself, not the outcome of a validation run,
    and has no bearing on Phase 9 scoring in this phase. Best-effort —
    a detection failure never blocks the upload response (already
    returned) and isn't surfaced as a job/pipeline failure."""
    db = SessionLocal()
    scratch_dir: Path | None = None
    try:
        project_file = db.get(ProjectFile, project_file_id)
        if project_file is None:
            return None

        scratch_dir, skip_detail = _extract_project_zip(project_file, "airs-profile-")
        if skip_detail is not None:
            return None

        result = ProjectProfileDetector().detect(scratch_dir)
        ProjectProfileService.upsert(db, project_file.project_id, result)
        return project_file.project_id
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)
        db.close()


def _refresh_project_profile(db, job: ValidationJob, scratch_dir: Path):
    """M3-I — re-run detection against this job's extracted source and
    persist it, so the whole pipeline sees a current profile. Returns the
    refreshed ProjectProfile, or the existing persisted one if detection
    raises (never fails the caller)."""
    try:
        result = ProjectProfileDetector().detect(scratch_dir)
        return ProjectProfileService.upsert(db, job.project_id, result)
    except Exception:  # noqa: BLE001 — detection is best-effort; keep the prior profile
        return db.query(ProjectProfile).filter(ProjectProfile.project_id == job.project_id).first()


@celery_app.task(name="app.worker.tasks.static_analysis_task", bind=True, **_HEAVY_STAGE_LIMITS)
def static_analysis_task(self, job_id: str) -> str:
    db = SessionLocal()
    scratch_dir: Path | None = None
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.STATIC_ANALYSIS)

        scratch_dir, skip_detail = _extract_project_file(job, "airs-static-")
        if skip_detail is not None:
            detail = skip_detail
        else:
            # M3-I: refresh Project Understanding from THIS run's actual
            # source before any stage consumes it. Detection first runs
            # fire-and-forget right after upload; re-deriving it here at
            # the head of the pipeline means every analysis — including a
            # re-run — uses a profile from the current detector against
            # the bytes actually being analysed, and self-heals a failed
            # or absent initial detection. Historical ValidationReport /
            # ValidationMatrix rows are independent snapshots and are
            # unaffected. Best-effort: a detection error here must not
            # fail the stage — fall back to the persisted profile.
            profile = _refresh_project_profile(db, job, scratch_dir)
            result = StaticAnalysisOrchestrator().run(scratch_dir, profile)
            _persist_static_analysis(db, job_id, result)
            detail = _static_analysis_detail(result)

        ValidationJobService.complete_stage(db, job_id, PipelineStage.STATIC_ANALYSIS, detail=detail)
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.STATIC_ANALYSIS, error=_stage_error_message(exc))
        raise
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)
        db.close()


@celery_app.task(name="app.worker.tasks.dependency_validation_task", bind=True, **_HEAVY_STAGE_LIMITS)
def dependency_validation_task(self, job_id: str) -> str:
    db = SessionLocal()
    scratch_dir: Path | None = None
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.DEPENDENCY_VALIDATION)

        scratch_dir, skip_detail = _extract_project_file(job, "airs-deps-")
        if skip_detail is not None:
            detail = skip_detail
        else:
            profile = db.query(ProjectProfile).filter(ProjectProfile.project_id == job.project_id).first()
            result = DependencyAggregator().scan(scratch_dir, profile)
            _persist_dependency_analysis(db, job_id, result)
            detail = _dependency_detail(result)

        ValidationJobService.complete_stage(db, job_id, PipelineStage.DEPENDENCY_VALIDATION, detail=detail)
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.DEPENDENCY_VALIDATION, error=_stage_error_message(exc))
        raise
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)
        db.close()


_DEP_STATUS = {
    "analyzed": "ok",
    "no_dependencies": "not_applicable",
    "not_detected": "not_applicable",
    "unavailable": "unavailable",
    "error": "error",
    "insufficient_evidence": "insufficient_evidence",
}


def _persist_dependency_analysis(db, job_id: str, result) -> None:
    """One AnalysisResult per ecosystem/component, carrying an honest
    DependencyAnalysisOutcome, plus the DEPENDENCY Finding rows for any
    OSV advisory matches."""
    for eco in result.ecosystems:
        vuln_findings = [f for e in [eco] for f in _eco_findings(eco)]
        counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        for v in eco.vulnerabilities:
            counts[v.severity] = counts.get(v.severity, 0) + 1
        _persist_tool_result(
            db,
            job_id,
            PipelineStage.DEPENDENCY_VALIDATION,
            tool_name="dependency-scan",
            status=_DEP_STATUS.get(eco.outcome.value, "error"),
            language=eco.component_language,
            raw_output={
                "ecosystem": eco.ecosystem.value,
                "outcome": eco.outcome.value,
                "scanner": eco.scanner,
                "source_file": eco.source_file,
                "lockfile_used": eco.lockfile_used,
                "package_count": eco.package_count,
                "vulnerable": len({v.package for v in eco.vulnerabilities}),
                "severity_counts": counts,
                "detail": eco.detail,
                "component_id": eco.component_id,
                "component_role": eco.component_role,
                # legacy keys the scoring aggregator / report summary read
                "total_dependencies": eco.package_count if eco.outcome.value == "analyzed" else 0,
            },
            duration_ms=0,
            findings=vuln_findings,
        )


def _eco_findings(eco):
    from app.analysis.dependencies.base import _vuln_to_finding

    return [_vuln_to_finding(v, eco.source_file) for v in eco.vulnerabilities]


def _dependency_detail(result) -> str:
    if not result.ecosystems:
        return "No dependency manifest for a supported ecosystem was found."
    parts = []
    for e in result.ecosystems:
        parts.append(f"{e.ecosystem.value}: {e.outcome.value} ({e.package_count} deps, {len(e.vulnerabilities)} advisory match(es))")
    return " · ".join(parts)


@celery_app.task(name="app.worker.tasks.sandbox_execution_task", bind=True, **_HEAVY_STAGE_LIMITS)
def sandbox_execution_task(self, job_id: str) -> str:
    db = SessionLocal()
    scratch_dir: Path | None = None
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.SANDBOX_EXECUTION)

        scratch_dir, skip_detail = _extract_project_file(job, "airs-sandbox-")
        if skip_detail is not None:
            detail = skip_detail
        else:
            detail = _build_and_start_sandbox(db, job, scratch_dir)

        ValidationJobService.complete_stage(db, job_id, PipelineStage.SANDBOX_EXECUTION, detail=detail)
        return job_id
    except docker.errors.DockerException as exc:
        # AIRS's own Docker environment is unavailable — that is not the
        # uploaded project's fault, so it must NOT fail the whole
        # analysis. Record an honest "could not assess", complete the
        # stage, and let the chain continue: static + dependency evidence
        # still stands and the report reflects reduced runtime coverage
        # (which surfaces as INSUFFICIENT_EVIDENCE for the runtime signals,
        # not a fabricated pass).
        _persist_tool_result(
            db,
            job_id,
            PipelineStage.SANDBOX_EXECUTION,
            tool_name="docker_build",
            status="error",
            raw_output={"reason": f"AIRS sandbox environment unavailable: {exc}"},
            duration_ms=0,
            findings=[],
        )
        ValidationJobService.complete_stage(
            db, job_id, PipelineStage.SANDBOX_EXECUTION, detail=_SANDBOX_ENV_UNAVAILABLE_DETAIL
        )
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.SANDBOX_EXECUTION, error=_stage_error_message(exc))
        raise
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)
        db.close()


def _build_and_start_sandbox(db, job: ValidationJob, scratch_dir: Path) -> str:
    """Builds the image, then (on success) starts it and leaves it
    RUNNING — app/worker/tasks.py's `runtime_analysis_task` re-derives
    the container/port from the AnalysisResult row persisted here (not
    via Celery chain return values, per run_pipeline's own .si() design)
    and owns tearing it down. Every failure path here removes whatever
    it started before returning, so nothing is ever left orphaned within
    this stage."""
    job_id = job.id
    build_result = build_image(scratch_dir)
    _persist_tool_result(
        db,
        job_id,
        PipelineStage.SANDBOX_EXECUTION,
        tool_name="docker_build",
        status=build_result.status,
        raw_output={
            "image_id": build_result.image_id,
            "exposed_port": build_result.exposed_port,
            "reason": build_result.reason,
            "log_tail": build_result.log_tail,
        },
        duration_ms=build_result.duration_ms,
        findings=[],
    )

    if build_result.status != "ok":
        return build_result.reason or "Build did not produce a runnable image."

    def _persist_container_started(container_id: str) -> None:
        job.active_container_id = container_id
        db.add(job)
        db.commit()

    run_result = SandboxRunner().start(
        build_result.image_id, build_result.exposed_port, on_container_started=_persist_container_started
    )

    run_findings: list[FindingData] = []
    if run_result.status == "crashed":
        run_findings.append(
            FindingData(
                severity=Severity.CRITICAL,
                category=FindingCategory.RUNTIME,
                title="Container crashed during sandbox startup",
                description=f"Exit code {run_result.exit_code}. {run_result.logs_tail[-500:]}",
                source_tool="docker_run",
                effort=Effort.LARGE,
            )
        )

    _persist_tool_result(
        db,
        job_id,
        PipelineStage.SANDBOX_EXECUTION,
        tool_name="docker_run",
        status=run_result.status,
        raw_output={
            "container_id": run_result.container_id,
            "host_port": run_result.host_port,
            "container_port": build_result.exposed_port,
            "exit_code": run_result.exit_code,
            "reason": run_result.reason,
            "logs_tail": run_result.logs_tail,
        },
        duration_ms=run_result.duration_ms,
        findings=run_findings,
    )

    if run_result.status != "ok":
        # SandboxRunner already removed the container on this path — just
        # make sure the job doesn't still think one is active.
        job.active_container_id = None
        db.add(job)
        return run_result.reason or f"Container did not start successfully ({run_result.status})."

    return f"Image built and container started, healthy on port {run_result.host_port}."


@celery_app.task(name="app.worker.tasks.runtime_analysis_task", bind=True, **_HEAVY_STAGE_LIMITS)
def runtime_analysis_task(self, job_id: str) -> str:
    db = SessionLocal()
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.RUNTIME_ANALYSIS)

        sandbox_result = (
            db.query(AnalysisResult)
            .filter(
                AnalysisResult.job_id == job_id,
                AnalysisResult.stage == PipelineStage.SANDBOX_EXECUTION,
                AnalysisResult.tool_name == "docker_run",
            )
            .first()
        )
        raw = (sandbox_result.raw_output or {}) if sandbox_result else {}
        container_id = raw.get("container_id")
        host_port = raw.get("host_port")

        if sandbox_result is None or sandbox_result.status != "ok" or not container_id or not host_port:
            detail = "No running container from Sandbox Execution to test — runtime monitoring skipped."
        else:
            try:
                detail = _load_test_and_sample(db, job_id, container_id, host_port)
            finally:
                force_remove_container(container_id)
                job.active_container_id = None
                db.add(job)

        ValidationJobService.complete_stage(db, job_id, PipelineStage.RUNTIME_ANALYSIS, detail=detail)
        return job_id
    except docker.errors.DockerException as exc:
        # Same rule as sandbox_execution_task: AIRS's container
        # environment being unavailable is not the project's failure.
        _persist_tool_result(
            db,
            job_id,
            PipelineStage.RUNTIME_ANALYSIS,
            tool_name="resource_sampler",
            status="error",
            raw_output={"reason": f"AIRS sandbox environment unavailable: {exc}"},
            duration_ms=0,
            findings=[],
        )
        ValidationJobService.complete_stage(
            db,
            job_id,
            PipelineStage.RUNTIME_ANALYSIS,
            detail="Runtime monitoring could not run — AIRS's container environment was unavailable.",
        )
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.RUNTIME_ANALYSIS, error=_stage_error_message(exc))
        raise
    finally:
        db.close()


def _load_test_and_sample(db, job_id: str, container_id: str, host_port: int) -> str:
    """Runs k6 and the resource sampler concurrently (not one after the
    other) by polling the k6 subprocess's own liveness — matching
    BACKEND_ARCHITECTURE.md §10's "concurrently: a resource sampler
    polls..." design. Per-sample `response_time`/`requests` are left at
    0 rather than approximated from k6's end-of-test aggregate — k6's
    default summary export doesn't give a real per-interval breakdown,
    and distributing the aggregate evenly across buckets would be
    inventing granularity that doesn't exist, not reporting it."""
    base_url = f"http://127.0.0.1:{host_port}"
    k6 = K6Runner()

    if not k6.is_installed():
        _persist_tool_result(
            db,
            job_id,
            PipelineStage.RUNTIME_ANALYSIS,
            tool_name="k6",
            status="not_installed",
            raw_output={"reason": f"{settings.k6_binary_path!r} not found on PATH"},
            duration_ms=0,
            findings=[],
        )
        return "k6 not installed — load test and resource sampling skipped."

    sampler = ResourceSampler()
    samples = []
    findings: list[FindingData] = []
    run = k6.start(base_url)
    while run.process.poll() is None:
        sample = sampler.sample_one(container_id)
        if sample is None:
            findings.append(
                FindingData(
                    severity=Severity.CRITICAL,
                    category=FindingCategory.RUNTIME,
                    title="Container terminated unexpectedly during load test",
                    description="The sandboxed container was no longer reachable while the load test was still running.",
                    source_tool="resource_sampler",
                    effort=Effort.LARGE,
                )
            )
            break
        samples.append(sample)
        time.sleep(settings.runtime_sampler_interval_seconds)

    k6_result = k6.collect(run)

    _persist_tool_result(
        db,
        job_id,
        PipelineStage.RUNTIME_ANALYSIS,
        tool_name="k6",
        status=k6_result.status,
        raw_output={
            "p95_response_time_ms": k6_result.p95_response_time_ms,
            "api_success_rate_percent": k6_result.api_success_rate_percent,
            "error_rate_percent": k6_result.error_rate_percent,
            "total_requests": k6_result.total_requests,
            "reason": k6_result.reason,
        },
        duration_ms=k6_result.duration_ms,
        findings=[],
    )

    time_series = [
        {"time": s.time, "cpu": s.cpu, "memory": s.memory, "response_time": 0.0, "requests": 0} for s in samples
    ]
    avg_cpu = round(sum(s.cpu for s in samples) / len(samples), 2) if samples else 0.0
    avg_memory = round(sum(s.memory for s in samples) / len(samples), 2) if samples else 0.0

    _persist_tool_result(
        db,
        job_id,
        PipelineStage.RUNTIME_ANALYSIS,
        tool_name="resource_sampler",
        status="ok" if samples else "error",
        raw_output={"cpu_usage_percent": avg_cpu, "memory_usage_percent": avg_memory, "time_series": time_series},
        duration_ms=0,
        findings=findings,
    )

    if k6_result.status == "ok":
        return (
            f"Load test complete: {k6_result.total_requests} requests, "
            f"p95 {k6_result.p95_response_time_ms}ms, {k6_result.error_rate_percent}% errors."
        )
    return f"Runtime monitoring incomplete: {k6_result.reason}"


@celery_app.task(name="app.worker.tasks.force_stop_container_task")
def force_stop_container_task(container_id: str) -> None:
    """Dispatched by ValidationJobService.cancel() — runs on the worker,
    which is guaranteed Docker access (the API process never touches
    Docker directly, keeping the existing "worker touches infra, API
    touches DB" boundary). Best-effort: force_remove_container is
    itself a no-op if the container is already gone."""
    force_remove_container(container_id)


@celery_app.task(name="app.worker.tasks.reconcile_stale_jobs_task")
def reconcile_stale_jobs_task() -> dict:
    """Celery Beat-scheduled stall watchdog. Force-fails any job still
    marked RUNNING whose pipeline hasn't advanced a stage within
    `settings.job_stale_after_seconds` — the case where a worker was
    killed mid-run and no task's own `except` block ever fired. The lazy
    check in ValidationJobService.get_owned() already heals a stalled
    job the moment the frontend polls it; this covers jobs nobody is
    watching so they don't sit RUNNING in the database forever."""
    db = SessionLocal()
    try:
        failed = ValidationJobService.reconcile_all_stale(db)
        return {"failed": failed}
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.janitor_sweep_task")
def janitor_sweep_task() -> dict:
    """Celery Beat-scheduled safety net (BACKEND_ARCHITECTURE.md §7) —
    force-removes any sandbox container older than its expected max
    lifetime, independent of whether the owning pipeline task is still
    alive. This is the backstop under runner.py's own try/finally and
    force_stop_container_task's cancellation path, not a replacement
    for either."""
    client = get_docker_client()
    cutoff_ts = datetime.now(timezone.utc).timestamp() - settings.janitor_max_container_age_minutes * 60
    try:
        containers = client.containers.list(all=True, filters={"network": settings.sandbox_network_name})
    except docker.errors.APIError as exc:
        return {"removed": [], "error": str(exc)}

    removed = []
    for container in containers:
        created_at = container.attrs.get("Created", "")
        try:
            created_ts = datetime.fromisoformat(created_at.replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError):
            continue
        if created_ts < cutoff_ts:
            force_remove_container(container.id)
            removed.append(container.id)
    return {"removed": removed}


@celery_app.task(name="app.worker.tasks.signal_aggregation_task", bind=True, **_LIGHT_STAGE_LIMITS)
def signal_aggregation_task(self, job_id: str) -> str:
    db = SessionLocal()
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.SIGNAL_AGGREGATION)

        profile = load_scoring_profile()
        raw = SignalAggregator().compute(db, job_id, profile)

        _persist_tool_result(
            db,
            job_id,
            PipelineStage.SIGNAL_AGGREGATION,
            tool_name="signal_aggregator",
            status="ok",
            raw_output={
                "security_score": raw.security_score,
                "dependency_health": raw.dependency_health,
                "runtime_stability": raw.runtime_stability,
                "architecture_health": raw.architecture_health,
                "maintainability": raw.maintainability,
                "resource_efficiency": raw.resource_efficiency,
                "technical_debt_score": raw.technical_debt_score,
                "critical_findings_count": raw.critical_findings_count,
                "human_attention_required_count": raw.human_attention_required_count,
                "deployment_confidence_pre_gates": raw.deployment_confidence_pre_gates,
                "deployment_confidence_coverage_ratio": raw.deployment_confidence_coverage_ratio,
            },
            duration_ms=0,
            findings=[],
        )

        computed = sum(
            1
            for v in (raw.security_score, raw.dependency_health, raw.runtime_stability, raw.architecture_health, raw.maintainability)
            if v is not None
        )
        detail = f"{computed}/5 deployment-confidence inputs measured · {raw.critical_findings_count} critical findings"

        ValidationJobService.complete_stage(db, job_id, PipelineStage.SIGNAL_AGGREGATION, detail=detail)
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.SIGNAL_AGGREGATION, error=_stage_error_message(exc))
        raise
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.deployment_assessment_task", bind=True, **_LIGHT_STAGE_LIMITS)
def deployment_assessment_task(self, job_id: str) -> str:
    db = SessionLocal()
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.DEPLOYMENT_ASSESSMENT)

        signal_result = (
            db.query(AnalysisResult)
            .filter(
                AnalysisResult.job_id == job_id,
                AnalysisResult.stage == PipelineStage.SIGNAL_AGGREGATION,
                AnalysisResult.tool_name == "signal_aggregator",
            )
            .first()
        )
        raw = (signal_result.raw_output or {}) if signal_result else {}
        profile = load_scoring_profile()
        confidence, status = apply_gates(
            raw.get("deployment_confidence_pre_gates"),
            raw.get("critical_findings_count", 0),
            raw.get("runtime_stability"),
            raw.get("deployment_confidence_coverage_ratio", 0.0),
            profile,
        )

        _persist_tool_result(
            db,
            job_id,
            PipelineStage.DEPLOYMENT_ASSESSMENT,
            tool_name="deployment_assessment",
            status="ok",
            raw_output={"deployment_confidence": confidence, "validation_status": status},
            duration_ms=0,
            findings=[],
        )

        detail = (
            f"Deployment confidence {confidence} · {status}"
            if confidence is not None
            else "Not enough measured signals to compute a deployment confidence."
        )
        ValidationJobService.complete_stage(db, job_id, PipelineStage.DEPLOYMENT_ASSESSMENT, detail=detail)
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.DEPLOYMENT_ASSESSMENT, error=_stage_error_message(exc))
        raise
    finally:
        db.close()


def _build_finding_summaries(db, job_id: str) -> list[FindingSummary]:
    """Capped at settings.ai_explanation_max_findings — token-cost and
    context-limit control only; never affects what's scored or counted
    (SignalAggregator reads Finding rows directly, not this capped
    list). CRITICAL/HIGH findings are always included first, so the cap
    only ever trims the least severe MEDIUM/LOW findings."""
    all_findings = db.query(Finding).filter(Finding.job_id == job_id).all()
    severity_order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}
    ordered = sorted(all_findings, key=lambda f: severity_order[f.severity])
    capped = ordered[: settings.ai_explanation_max_findings]
    return [
        FindingSummary(
            id=f.id,
            severity=f.severity.value,
            category=f.category.value,
            title=f.title,
            description=f.description,
            effort=f.effort.value,
            source_tool=f.source_tool,
            rule_id=f.rule_id,
            file_path=f.file_path,
            line_number=f.line_number,
        )
        for f in capped
    ]


@celery_app.task(name="app.worker.tasks.ai_explanation_task", bind=True, **_LIGHT_STAGE_LIMITS)
def ai_explanation_task(self, job_id: str) -> str:
    """Explains the report Phase 7 already scored — never recalculates
    or overrides a signal (BACKEND_ARCHITECTURE.md §13). Persists via
    the same AnalysisResult read-back pattern every other stage uses,
    not a real AIExplanation row directly: AIExplanation.report_id is a
    NOT NULL FK to a ValidationReport that doesn't exist until
    generate_report_task creates it (see that task's docstring).

    A provider failure (missing key, timeout, rate limit, malformed
    response) is caught here and recorded as status=error/timeout — it
    never escapes to the outer except block, so it can never fail this
    stage or the job. AI failure is a missing explanation, not a
    validation failure. Only genuine infrastructure errors (e.g. a DB
    write failing) reach the outer handler."""
    db = SessionLocal()
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id
        ValidationJobService.start_stage(db, job_id, PipelineStage.AI_EXPLANATION)

        explanation_input = ExplanationInput(
            signals=_build_signals(db, job_id),
            findings=_build_finding_summaries(db, job_id),
            stage_summaries={
                "static_analysis": _build_static_analysis_summary(db, job_id),
                "dependency": _build_dependency_summary(db, job_id),
                "runtime_analysis": _build_runtime_analysis_summary(db, job_id),
            },
        )

        started = time.monotonic()
        try:
            output = get_ai_explanation_provider().explain(explanation_input)
            status, summary, prioritized_findings, error = (
                AIExplanationStatus.OK,
                output.summary,
                output.prioritized_findings,
                None,
            )
        except AIExplanationTimeoutError as exc:
            status = AIExplanationStatus.TIMEOUT
            summary = "AI summary unavailable — the request timed out. See findings below."
            prioritized_findings, error = [], str(exc)
        except AIExplanationError as exc:
            status = AIExplanationStatus.ERROR
            summary = "AI summary unavailable — see findings below."
            prioritized_findings, error = [], str(exc)
        latency_ms = int((time.monotonic() - started) * 1000)

        _persist_tool_result(
            db,
            job_id,
            PipelineStage.AI_EXPLANATION,
            tool_name="anthropic",
            status=status.value,
            raw_output={
                "summary": summary,
                "prioritized_findings": prioritized_findings,
                "model_name": settings.anthropic_model,
                "prompt_template_version": settings.ai_prompt_template_version,
                "input_payload": {
                    "signals": explanation_input.signals,
                    "findings": [vars(f) for f in explanation_input.findings],
                    "stage_summaries": explanation_input.stage_summaries,
                },
                "error": error,
            },
            duration_ms=latency_ms,
            findings=[],
        )

        detail = "AI explanation generated." if status == AIExplanationStatus.OK else f"AI explanation unavailable ({status.value})."
        ValidationJobService.complete_stage(db, job_id, PipelineStage.AI_EXPLANATION, detail=detail)
        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.AI_EXPLANATION, error=_stage_error_message(exc))
        raise
    finally:
        db.close()


def _static_summary_rows(static_results: list) -> list:
    """The per-language `static-analysis` summary rows (one per language),
    each carrying an honest StaticAnalysisOutcome."""
    return [r for r in static_results if r.tool_name == "static-analysis"]


def _analyzed_summary_rows(static_results: list) -> list:
    """Only the languages that were genuinely analyzed — the ones whose
    file/line counts may be summed into the report's headline totals.
    An unsupported / not-applicable / insufficient-evidence language
    contributes 0, not its recognized-file count."""
    return [
        r
        for r in _static_summary_rows(static_results)
        if (r.raw_output or {}).get("outcome") in ("analyzed", "partial")
    ]


def _get_lines_scanned(db, job_id: str) -> int:
    """Real non-blank source line count summed across every language
    static analysis actually scanned. 0 = nothing measured (honest,
    not a guess)."""
    static_results = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS)
        .all()
    )
    analyzed_rows = _analyzed_summary_rows(static_results)
    if _static_summary_rows(static_results):
        return sum(int((r.raw_output or {}).get("lines_scanned", 0)) for r in analyzed_rows)
    # Legacy shape (pre multi-language rows) — first row's value.
    return next(
        (r.raw_output.get("lines_scanned", 0) for r in static_results if r.raw_output and "lines_scanned" in r.raw_output),
        0,
    )


def _build_static_analysis_summary(db, job_id: str) -> dict | None:
    """None if the stage never persisted anything (e.g. a GitHub-sourced
    job with nothing to scan) — an honest "not computed", not a
    zeroed-out fake summary. `coverage` distinguishes a real scan (files
    actually found and analyzed) from a stage that ran but had nothing
    usable to scan (see static_coverage_status()) — the two used to be
    indistinguishable, which is what let a 0-files-scanned run be
    treated as "clean" by the scoring engine."""
    static_results = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS)
        .all()
    )
    if not static_results:
        return None

    summary_rows = _static_summary_rows(static_results)
    files_scanned = (
        sum(int((r.raw_output or {}).get("files_scanned", 0)) for r in _analyzed_summary_rows(static_results))
        if summary_rows
        else next(
            (r.raw_output.get("files_scanned", 0) for r in static_results if r.raw_output and "files_scanned" in r.raw_output),
            0,
        )
    )
    counts = dict(
        db.query(Finding.severity, func.count(Finding.id))
        .filter(
            Finding.job_id == job_id,
            Finding.category.in_(
                [
                    FindingCategory.SECURITY,
                    FindingCategory.ARCHITECTURE,
                    FindingCategory.MAINTAINABILITY,
                    FindingCategory.STYLE,
                    FindingCategory.CORRECTNESS,
                ]
            ),
        )
        .group_by(Finding.severity)
        .all()
    )

    languages = [
        {
            "language": (r.raw_output or {}).get("language"),
            "outcome": (r.raw_output or {}).get("outcome"),
            "coverage": (r.raw_output or {}).get("coverage"),
            "files_analyzed": int((r.raw_output or {}).get("files_scanned", 0)),
            "lines_analyzed": int((r.raw_output or {}).get("lines_scanned", 0)),
            "tools": (r.raw_output or {}).get("tools", []),
        }
        for r in summary_rows
        if (r.raw_output or {}).get("language")
    ]

    return {
        "files_scanned": files_scanned,
        "critical_findings": counts.get(Severity.CRITICAL, 0),
        "high_findings": counts.get(Severity.HIGH, 0),
        "medium_findings": counts.get(Severity.MEDIUM, 0),
        "low_findings": counts.get(Severity.LOW, 0),
        "coverage": static_analysis_report_coverage(static_results),
        "languages": languages,
    }


def _build_dependency_summary(db, job_id: str) -> dict | None:
    rows = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.DEPENDENCY_VALIDATION)
        .all()
    )
    if not rows:
        return None

    eco_rows = [r for r in rows if r.tool_name == "dependency-scan"]
    ecosystems = []
    total = 0
    vulnerable_pkgs = 0
    for r in eco_rows:
        raw = r.raw_output or {}
        if raw.get("outcome") == "analyzed":
            total += int(raw.get("package_count", 0))
            vulnerable_pkgs += int(raw.get("vulnerable", 0))
        ecosystems.append(
            {
                "ecosystem": raw.get("ecosystem"),
                "outcome": raw.get("outcome"),
                "scanner": raw.get("scanner", "osv.dev"),
                "scanner_status": r.status,
                "source_file": raw.get("source_file"),
                "lockfile_used": bool(raw.get("lockfile_used")),
                "package_count": int(raw.get("package_count", 0)),
                "vulnerable": int(raw.get("vulnerable", 0)),
                "severity_counts": raw.get("severity_counts", {}),
                "detail": raw.get("detail", ""),
                "component_role": raw.get("component_role"),
                "component_language": raw.get("component_language"),
            }
        )

    return {
        "total_dependencies": total,
        "outdated": 0,  # OSV reports known vulns only, not staleness — never fabricated
        "vulnerable": vulnerable_pkgs,
        "unmaintained": 0,
        "coverage": dependency_coverage_status(rows),
        "ecosystems": ecosystems,
    }


def _build_runtime_analysis_summary(db, job_id: str) -> dict | None:
    """None if the resource sampler never persisted anything (e.g. no
    container to test, or it died before a single sample) — an honest
    "not computed", matching the static/dependency summary builders."""
    results = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.RUNTIME_ANALYSIS)
        .all()
    )
    by_tool = {r.tool_name: (r.raw_output or {}) for r in results}
    sampler_data = by_tool.get("resource_sampler")
    if not sampler_data:
        return None

    k6_data = by_tool.get("k6") or {}
    return {
        "cpu_usage_percent": sampler_data.get("cpu_usage_percent", 0.0),
        "memory_usage_percent": sampler_data.get("memory_usage_percent", 0.0),
        "p95_response_time_ms": k6_data.get("p95_response_time_ms") or 0.0,
        "api_success_rate_percent": k6_data.get("api_success_rate_percent") or 0.0,
        "error_rate_percent": k6_data.get("error_rate_percent") or 0.0,
        "time_series": sampler_data.get("time_series", []),
    }


def _build_signals(db, job_id: str) -> dict:
    """Reads back what signal_aggregation_task/deployment_assessment_task
    persisted — None for anything never computed, matching every other
    summary builder's honesty rule. If SIGNAL_AGGREGATION/DEPLOYMENT_ASSESSMENT
    never ran (shouldn't happen via the normal chain, but this stays
    defensive rather than assuming), everything comes back None/0."""
    signal_result = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.SIGNAL_AGGREGATION,
            AnalysisResult.tool_name == "signal_aggregator",
        )
        .first()
    )
    signals_raw = (signal_result.raw_output or {}) if signal_result else {}

    deployment_result = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.DEPLOYMENT_ASSESSMENT,
            AnalysisResult.tool_name == "deployment_assessment",
        )
        .first()
    )
    deployment_raw = (deployment_result.raw_output or {}) if deployment_result else {}

    return {
        "deployment_confidence": deployment_raw.get("deployment_confidence"),
        "validation_status": deployment_raw.get("validation_status"),
        "runtime_stability": signals_raw.get("runtime_stability"),
        "architecture_health": signals_raw.get("architecture_health"),
        "dependency_health": signals_raw.get("dependency_health"),
        "security_score": signals_raw.get("security_score"),
        "maintainability": signals_raw.get("maintainability"),
        "resource_efficiency": signals_raw.get("resource_efficiency"),
        "technical_debt_score": signals_raw.get("technical_debt_score"),
        "critical_findings_count": signals_raw.get("critical_findings_count", 0),
        "human_attention_required_count": signals_raw.get("human_attention_required_count", 0),
    }


def _build_score_delta(db, project_id: str, deployment_confidence: int | None) -> int:
    """Diffs against the project's previous ValidationReport, if any.
    Defaults to 0 (not None — score_delta_since_last_run is non-nullable
    in the schema) when there's no prior report or either side wasn't
    measured — "no change from nothing" is the honest reading here,
    unlike deployment_confidence itself where None is more honest than 0."""
    if deployment_confidence is None:
        return 0
    previous = (
        db.query(ValidationReport)
        .filter(ValidationReport.project_id == project_id)
        .order_by(ValidationReport.generated_at.desc())
        .first()
    )
    if previous is None or previous.deployment_confidence is None:
        return 0
    return deployment_confidence - previous.deployment_confidence


def _persist_ai_explanation(db, job_id: str, report_id: str) -> None:
    """The only place a real AIExplanation row is ever created:
    AIExplanation.report_id is a NOT NULL FK, and no ValidationReport
    exists until this task creates one — see ai_explanation_task's
    docstring for the other half of this design. Reads back whatever
    that stage persisted (success, error, or timeout — it always
    persists something) and turns it into the real row. Defensive
    no-op if the AnalysisResult is somehow missing, matching every
    other `_build_*` helper's "stay defensive rather than assuming"
    rule — shouldn't happen via the normal chain."""
    ai_result = (
        db.query(AnalysisResult)
        .filter(
            AnalysisResult.job_id == job_id,
            AnalysisResult.stage == PipelineStage.AI_EXPLANATION,
            AnalysisResult.tool_name == "anthropic",
        )
        .first()
    )
    if ai_result is None:
        return
    raw = ai_result.raw_output or {}
    db.add(
        AIExplanation(
            report_id=report_id,
            model_name=raw.get("model_name"),
            prompt_template_version=raw.get("prompt_template_version"),
            input_payload=raw.get("input_payload"),
            output_text=raw.get("summary"),
            latency_ms=ai_result.duration_ms,
            status=AIExplanationStatus(ai_result.status),
            error=raw.get("error"),
        )
    )


@celery_app.task(name="app.worker.tasks.generate_report_task", bind=True, **_LIGHT_STAGE_LIMITS)
def generate_report_task(self, job_id: str) -> str:
    """Marks REPORT_GENERATED and creates the one ValidationReport row
    for this job. `static_analysis_summary`/`dependency_summary`/
    `runtime_analysis_summary` (Phases 5-6) and every `EngineeringSignals`
    field (Phase 7) are now real — None only for whatever was genuinely
    never measured (BACKEND_ARCHITECTURE.md §11: never fabricated).
    Also creates the real `AIExplanation` row (Phase 8) once `report.id`
    exists: AIExplanation.report_id is a NOT NULL FK to this very row,
    so no attempt could be recorded before this moment even though the
    real AI call already happened, earlier in the chain, in
    ai_explanation_task."""
    db = SessionLocal()
    try:
        job = db.get(ValidationJob, job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return job_id

        ValidationJobService.start_stage(db, job_id, PipelineStage.REPORT_GENERATED)
        time.sleep(settings.pipeline_stub_stage_delay_seconds)

        static_analysis_summary = _build_static_analysis_summary(db, job_id)
        dependency_summary = _build_dependency_summary(db, job_id)
        runtime_analysis_summary = _build_runtime_analysis_summary(db, job_id)
        signals = _build_signals(db, job_id)
        score_delta = _build_score_delta(db, job.project_id, signals["deployment_confidence"])

        report = ValidationReport(
            job_id=job_id,
            project_id=job.project_id,
            generated_at=datetime.now(timezone.utc),
            lines_analyzed=_get_lines_scanned(db, job_id),
            cloud_cost_risk=RiskLevel.LOW,
            score_delta_since_last_run=score_delta,
            scoring_profile_version=load_scoring_profile().version,
            deployment_confidence=signals["deployment_confidence"],
            validation_status=ValidationVerdict(signals["validation_status"]) if signals["validation_status"] else None,
            runtime_stability=signals["runtime_stability"],
            architecture_health=signals["architecture_health"],
            dependency_health=signals["dependency_health"],
            security_score=signals["security_score"],
            maintainability=signals["maintainability"],
            resource_efficiency=signals["resource_efficiency"],
            technical_debt_score=signals["technical_debt_score"],
            critical_findings_count=signals["critical_findings_count"],
            human_attention_required_count=signals["human_attention_required_count"],
            static_analysis_summary=static_analysis_summary,
            dependency_summary=dependency_summary,
            runtime_analysis_summary=runtime_analysis_summary,
        )
        db.add(report)
        db.flush()
        report_id = report.id
        _persist_ai_explanation(db, job_id, report_id)

        ValidationJobService.complete_stage(
            db, job_id, PipelineStage.REPORT_GENERATED, detail=_STUB_DETAIL[PipelineStage.REPORT_GENERATED]
        )
        db.commit()

        ValidationJobService.complete_job(
            db,
            job_id,
            report_id=report_id,
            deployment_confidence=report.deployment_confidence,
            validation_status=report.validation_status,
            cloud_cost_risk=report.cloud_cost_risk,
        )

        # Deployment Validation Engine (Phase 2) — a second, independent
        # Celery chain associated with this job by job_id only. NOT a
        # PipelineStage, NOT part of this task's own chain: it never
        # touches ValidationStage/current_stage, so the existing
        # progress-tracking system (PIPELINE_STAGES/TERMINAL_STAGES on
        # the frontend) is completely unaffected by its presence,
        # success, or failure. Fire-and-forget — this response has
        # already been decided by the time it's dispatched. `expires`:
        # if no worker picks this up within an hour the job's report is
        # long done and replaying it (e.g. after a worker outage, when a
        # backlog drains) only wastes a sandbox slot — the matrix it
        # would produce is the same one a fresh re-run would.
        run_deployment_validation_task.apply_async(args=[job_id], expires=3600)

        return job_id
    except Exception as exc:
        ValidationJobService.fail_stage(db, job_id, PipelineStage.REPORT_GENERATED, error=_stage_error_message(exc))
        raise
    finally:
        db.close()


def _compute_readiness_score(db, job_id: str, checks):
    """Milestone 4 — the language-neutral Software Readiness Score,
    computed from the deployment matrix's own checks plus the
    per-language static-analysis OUTCOME (not tool count) and the k6
    success rate. Pure function; this wrapper just gathers its inputs."""
    from app.analysis.deployment.readiness_score import compute_readiness_score
    from app.models.enums import FindingCategory

    static_rows = [
        r
        for r in _stage_results_for(db, job_id, PipelineStage.STATIC_ANALYSIS)
        if r.tool_name == "static-analysis"
    ]
    outcomes = [(r.raw_output or {}).get("outcome") for r in static_rows]
    files = sum(
        int((r.raw_output or {}).get("files_scanned", 0) or 0)
        for r in static_rows
        if (r.raw_output or {}).get("outcome") in ("analyzed", "partial")
    )
    quality_findings = (
        db.query(Finding)
        .filter(
            Finding.job_id == job_id,
            Finding.category.in_([FindingCategory.STYLE, FindingCategory.CORRECTNESS]),
        )
        .count()
    )
    density = (quality_findings / files) if files > 0 else None

    k6 = next(
        (
            r
            for r in _stage_results_for(db, job_id, PipelineStage.RUNTIME_ANALYSIS)
            if r.tool_name == "k6" and r.status == "ok"
        ),
        None,
    )
    rate = (k6.raw_output or {}).get("api_success_rate_percent") if k6 else None

    try:
        return compute_readiness_score(
            checks, static_outcomes=outcomes, static_finding_density=density, runtime_success_rate=rate
        )
    except Exception:  # noqa: BLE001 — a scoring bug must never sink the matrix
        return None


def _stage_results_for(db, job_id: str, stage: PipelineStage) -> list:
    return (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == stage)
        .all()
    )


@celery_app.task(name="app.worker.tasks.run_deployment_validation_task", bind=True, **_HEAVY_STAGE_LIMITS)
def run_deployment_validation_task(self, job_id: str) -> str | None:
    """Deployment Validation Engine (Phase 2) — dispatched once,
    automatically, right after generate_report_task succeeds for this
    job. Independently testable (app/analysis/deployment/engine.py is
    pure and DB/Docker-mockable on its own); this task is just the
    thin persistence/orchestration wrapper, matching the shape every
    other stage task in this file already uses. Never touches
    PipelineStage/ValidationStage/current_stage.

    Known Phase 2 v1 limitation, accepted explicitly: cancelling the
    owning ValidationJob does not reach into a deployment-validation
    run already in progress the way it does for active_container_id.
    A hard wall-clock timeout inside CommandWorkspace and the existing
    janitor_sweep_task backstop are the safety nets for this phase,
    not a cancellation hook — see the Phase 2 approval notes."""
    db = SessionLocal()
    scratch_dir: Path | None = None
    try:
        job = db.get(ValidationJob, job_id)
        if job is None:
            return None

        profile = db.query(ProjectProfile).filter(ProjectProfile.project_id == job.project_id).first()
        if profile is None:
            # No Project Understanding profile — a GitHub source with
            # nothing to detect from, or profile detection failed.
            # Persist an explicit "couldn't run" matrix so the frontend
            # stops polling "still running…" forever.
            DeploymentValidationService.persist_unavailable(
                db, job, "Deployment validation could not run — no project profile was detected for this project."
            )
            return None

        scratch_dir, skip_detail = _extract_project_zip(job.project_file, "airs-deployment-")
        if skip_detail is not None:
            DeploymentValidationService.persist_unavailable(
                db, job, f"Deployment validation could not run — {skip_detail}"
            )
            return None

        result = run_deployment_validation(db, job_id, profile, scratch_dir)
        readiness = _compute_readiness_score(db, job_id, result.checks)
        DeploymentValidationService.persist(db, job, result.checks, result.evaluation, readiness)
        return job_id
    except Exception as exc:  # noqa: BLE001 — record the failure as a matrix rather than a silent dead task
        job = db.get(ValidationJob, job_id)
        if job is not None:
            DeploymentValidationService.persist_unavailable(
                db, job, f"Deployment validation stopped unexpectedly: {_stage_error_message(exc)}"
            )
        raise
    finally:
        if scratch_dir is not None:
            shutil.rmtree(scratch_dir, ignore_errors=True)
        db.close()


@celery_app.task(name="app.worker.tasks.run_pipeline", bind=True)
def run_pipeline(self, job_id: str) -> str:
    """Dispatched once, right after a ValidationJob is created (see
    app/api/validation.py). Builds the 8-stage chain and fires it — each
    signature uses `.si()` (immutable) rather than `.s()` because every
    stage needs the same job_id, not the previous stage's return value,
    which Celery would otherwise prepend as an extra positional arg."""
    workflow = chain(
        static_analysis_task.si(job_id),
        dependency_validation_task.si(job_id),
        sandbox_execution_task.si(job_id),
        runtime_analysis_task.si(job_id),
        signal_aggregation_task.si(job_id),
        deployment_assessment_task.si(job_id),
        ai_explanation_task.si(job_id),
        generate_report_task.si(job_id),
    )
    workflow.apply_async()
    return job_id
