"""
Proves the Celery task is correctly defined and executable — run in
"eager" mode (synchronously, in-process) so this doesn't require a real
Redis broker to be running. This is NOT the same as proving
FastAPI -> Redis -> Celery Worker works end to end over the network;
that requires the docker-compose.dev.yml Redis instance actually
running (see BACKEND/README.md's verification notes for that real
round trip).

The pipeline-chain tests below also run eagerly, and additionally
monkeypatch `app.worker.tasks.SessionLocal` to the same in-memory SQLite
engine `tests/conftest.py` uses for the API — real stub tasks open their
own DB session (they're not FastAPI request handlers, so the
`get_db` dependency override doesn't reach them), and without this
patch they'd try to talk to whatever `DATABASE_URL` is configured
(real Postgres in this dev environment), which would make pytest
depend on infrastructure it's designed to run without.
"""

import io
import zipfile
from unittest.mock import MagicMock

import httpx
import pytest

from app.analysis.ai.explanation_provider import AIExplanationError, ExplanationOutput
from app.analysis.runtime.load_test import K6Result, K6Run
from app.analysis.runtime.resource_sampler import ResourceSample
from app.models.ai_explanation import AIExplanation
from app.models.enums import AIExplanationStatus, PipelineStage
from app.worker.celery_app import celery_app
from app.worker.tasks import health_check_task


class _FakeAIProvider:
    """Stands in for AnthropicExplanationProvider — provider-internal
    behavior (request construction, response parsing, retry/error
    mapping) is exhaustively covered by test_ai_explanation.py; these
    pipeline tests only need to prove the stage/task wiring around
    whatever the provider returns or raises."""

    def __init__(self, summary="AI-generated explanation of the report.", prioritized=None, exc=None):
        self._summary = summary
        self._prioritized = prioritized or []
        self._exc = exc

    def explain(self, explanation_input):
        if self._exc is not None:
            raise self._exc
        return ExplanationOutput(summary=self._summary, prioritized_findings=self._prioritized)


def test_health_check_task_is_registered():
    assert "app.worker.tasks.health_check_task" in celery_app.tasks


def test_health_check_task_runs_eagerly():
    celery_app.conf.task_always_eager = True
    try:
        result = health_check_task.delay()
        payload = result.get()
    finally:
        celery_app.conf.task_always_eager = False

    assert payload["status"] == "ok"
    assert "checked_at" in payload


def _create_project(client, headers, name="Pipeline Target"):
    return client.post(
        "/projects", headers=headers, data={"name": name, "source": "github", "sourceRef": "x/y"}
    ).json()


def _build_fixture_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("main.py", "import os\n\n\ndef f():\n    x = 1\n    return 2\n")
        zf.writestr("requirements.txt", "badpkg==1.0.0\n")
    return buf.getvalue()


class _FakeOSVResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _FakeOSVClient:
    """Stands in for httpx.Client in app.analysis.dependencies.osv — the
    batch endpoint returns advisory ids, the per-id endpoint hydrates
    them. Covers the real _normalize / severity path in osv.py."""

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, json=None):  # noqa: A002
        return _FakeOSVResponse({"results": [{"vulns": [{"id": "GHSA-test"}]}]})

    def get(self, url):
        return _FakeOSVResponse(
            {
                "id": "GHSA-test",
                "summary": "simulated vulnerability",
                "severity": [
                    {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}
                ],
                "references": [{"type": "ADVISORY", "url": "https://osv.dev/vulnerability/GHSA-test"}],
            }
        )


def _create_zip_project(client, headers, name="Zip Pipeline Target"):
    zip_bytes = _build_fixture_zip()
    return client.post(
        "/projects",
        headers=headers,
        data={"name": name},
        files={"file": ("project.zip", io.BytesIO(zip_bytes), "application/zip")},
    ).json()


def test_full_pipeline_chain_completes_job_and_creates_report(client, register_user, monkeypatch):
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()

    assert response["currentStage"] == "completed"
    assert response["outcome"] == "passed"
    assert response["reportId"] is not None
    assert len(response["stages"]) == 9
    assert all(s["status"] == "completed" for s in response["stages"])

    report = client.get(f"/reports/{response['reportId']}", headers=headers)
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["jobId"] == job["id"]
    assert body["signals"]["criticalFindingsCount"] == 0
    assert body["signals"]["deploymentConfidence"] is None
    # Phase 8: AI_EXPLANATION now runs for real (mocked provider here) —
    # it explains whatever was computed, even a report with no measured
    # signals, so aiExplanation is populated regardless.
    assert body["aiExplanation"] == "AI-generated explanation of the report."


def test_call_with_retries_recovers_from_transient_failure(monkeypatch):
    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module.settings, "osv_retry_backoff_seconds", 0.0)

    attempts = {"count": 0}

    def flaky():
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise httpx.ConnectTimeout("simulated")
        return "ok"

    assert tasks_module._call_with_retries(flaky) == "ok"
    assert attempts["count"] == 3


def test_call_with_retries_raises_after_exhausting_attempts(monkeypatch):
    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module.settings, "osv_retry_backoff_seconds", 0.0)

    def always_fails():
        raise httpx.ConnectTimeout("simulated")

    with pytest.raises(httpx.ConnectTimeout):
        tasks_module._call_with_retries(always_fails, max_attempts=3)


def test_full_pipeline_with_zip_upload_produces_real_findings_and_summaries(client, register_user, monkeypatch):
    """Extends the Phase 4 chain test with an actual zip upload — real
    pylint/bandit findings from a genuinely bad fixture file, and a real
    (mocked-HTTP) OSV dependency match — while confirming the still-
    stubbed phase (runtime analysis, no Dockerfile in this fixture)
    remains honestly null, keeping the real/stub boundary visible in the
    report. AI_EXPLANATION is real as of Phase 8 (provider mocked)."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr("app.analysis.dependencies.osv.httpx.Client", _FakeOSVClient)
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    headers, _ = register_user()
    project = _create_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["currentStage"] == "completed"
    assert response["outcome"] == "passed"
    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert "files scanned" in stages_by_name["static_analysis"]["detail"]
    assert "analyzed" in stages_by_name["dependency_validation"]["detail"]
    assert "advisory match(es)" in stages_by_name["dependency_validation"]["detail"]

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()

    assert report["staticAnalysis"]["filesScanned"] == 1
    assert report["staticAnalysis"]["mediumFindings"] + report["staticAnalysis"]["lowFindings"] > 0

    # Regression: lines_analyzed used to be hardcoded to 0 on every report
    # regardless of what was actually scanned (app/worker/tasks.py's
    # generate_report_task). It's now the real non-blank line count of
    # the files static analysis scanned (StaticAnalysisOrchestrator).
    assert report["linesAnalyzed"] > 0

    assert report["dependencies"]["totalDependencies"] == 1
    assert report["dependencies"]["vulnerable"] == 1
    assert report["dependencies"]["outdated"] == 0  # honest gap: OSV covers vulns, not staleness

    assert len(report["recommendations"]) > 0
    assert any(r["category"] == "dependency" for r in report["recommendations"])

    # Phase 7: static analysis + dependency validation both ran for real,
    # so deploymentConfidence is now genuinely computed (not stubbed) —
    # a renormalized weighted average over the signals that ARE present.
    # No sandbox/runtime here (no Dockerfile in this fixture), so
    # runtimeStability stays honestly null and doesn't enter the average.
    signals = report["signals"]
    assert signals["securityScore"] is not None
    assert signals["architectureHealth"] is not None
    assert signals["maintainability"] is not None
    assert signals["dependencyHealth"] is not None
    assert signals["runtimeStability"] is None  # never measured in this fixture
    assert signals["deploymentConfidence"] is not None
    assert 0 <= signals["deploymentConfidence"] <= 100
    assert signals["validationStatus"] is not None

    # Still stubbed: no Dockerfile in this fixture, so sandbox/runtime never ran.
    assert report["runtimeAnalysis"] is None
    # Phase 8: real (mocked) AI explanation.
    assert report["aiExplanation"] == "AI-generated explanation of the report."


def _create_dockerfile_zip_project(client, headers, name="Sandbox Target"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Dockerfile", "FROM scratch\nEXPOSE 8000\n")
        zf.writestr("main.py", "print('hi')\n")
    return client.post(
        "/projects", headers=headers, data={"name": name}, files={"file": ("project.zip", buf.getvalue(), "application/zip")}
    ).json()


def test_full_pipeline_runs_sandbox_and_reports_runtime_summary(client, register_user, monkeypatch):
    """Docker and k6 are both mocked here (see test_sandbox.py/test_runtime.py
    for the unit-level coverage of each in isolation) — this test's job
    is proving the two stages wire together correctly end to end: a
    built image starts a container, runtime monitoring picks that exact
    container back up (via the AnalysisResult row sandbox_execution_task
    persisted, not a chain return value), and the final report's
    runtimeAnalysis is finally non-null with the merged shape."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(tasks_module.settings, "runtime_sampler_interval_seconds", 0.0)
    monkeypatch.setattr("app.analysis.dependencies.osv.httpx.Client", _FakeOSVClient)

    fake_image = MagicMock()
    fake_image.id = "sha256:fakeimage"
    fake_image.attrs = {"Config": {"ExposedPorts": {"8000/tcp": {}}}}
    fake_container = MagicMock()
    fake_container.id = "fakecontaineridfakecontainerid"
    fake_container.status = "running"
    fake_container.attrs = {"NetworkSettings": {"Ports": {"8000/tcp": [{"HostPort": "34567"}]}}}
    fake_client = MagicMock()
    fake_client.images.build.return_value = (fake_image, iter([]))
    fake_client.containers.run.return_value = fake_container
    fake_client.containers.get.return_value = fake_container

    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr("app.analysis.sandbox.cleanup.get_docker_client", lambda: fake_client)
    monkeypatch.setattr(tasks_module.SandboxRunner, "_wait_for_health", lambda self, port: True)

    fake_k6_process = MagicMock()
    fake_k6_process.poll.side_effect = [None, None, 0]

    def _fake_k6_start(self, base_url):
        return K6Run(process=fake_k6_process, script_dir=None, summary_path=None, started=0.0)

    def _fake_k6_collect(self, run):
        return K6Result(
            status="ok", p95_response_time_ms=110.0, api_success_rate_percent=99.0,
            error_rate_percent=1.0, total_requests=42, duration_ms=100,
        )

    monkeypatch.setattr(tasks_module.K6Runner, "is_installed", lambda self: True)
    monkeypatch.setattr(tasks_module.K6Runner, "start", _fake_k6_start)
    monkeypatch.setattr(tasks_module.K6Runner, "collect", _fake_k6_collect)
    monkeypatch.setattr(
        tasks_module.ResourceSampler, "sample_one", lambda self, cid: ResourceSample(time="00:00", cpu=12.5, memory=30.0)
    )

    headers, _ = register_user()
    project = _create_dockerfile_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"
    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert "healthy on port" in stages_by_name["sandbox_execution"]["detail"]
    assert "Load test complete" in stages_by_name["runtime_analysis"]["detail"]

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    runtime = report["runtimeAnalysis"]
    assert runtime is not None
    assert runtime["cpuUsagePercent"] == 12.5
    assert runtime["memoryUsagePercent"] == 30.0
    assert runtime["p95ResponseTimeMs"] == 110.0
    assert runtime["apiSuccessRatePercent"] == 99.0
    assert len(runtime["timeSeries"]) == 2
    assert runtime["timeSeries"][0]["cpu"] == 12.5

    # Container was torn down by runtime_analysis_task's own finally block
    fake_container.remove.assert_called()

    # Phase 7: runtimeStability is now genuinely derived from the mocked
    # k6 success rate (99.0 -> round 99), and resourceEfficiency from the
    # mocked cpu/memory samples (100 - max(12.5, 30.0) = 70) — real math
    # over real (here, mocked-at-the-boundary) inputs, not a stub.
    signals = report["signals"]
    assert signals["runtimeStability"] == 99
    assert signals["resourceEfficiency"] == 70
    assert signals["deploymentConfidence"] is not None


def test_sandbox_crash_finding_hard_caps_deployment_confidence(client, register_user, monkeypatch):
    """End-to-end proof that a real CRITICAL Finding (a sandbox crash,
    persisted by sandbox_execution_task itself) flows through to
    deployment_assessment_task's hard gate. This is a deterministic
    assertion despite going through the real pipeline: BACKEND_ARCHITECTURE.md
    §12's gate caps deployment_confidence to a fixed value whenever any
    critical finding exists, regardless of what the pre-gate weighted
    score would otherwise have been — see test_signal_aggregation.py for
    the gate math itself in isolation; this test proves the wiring."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr("app.analysis.dependencies.osv.httpx.Client", _FakeOSVClient)

    fake_image = MagicMock()
    fake_image.id = "sha256:fakeimage"
    fake_image.attrs = {"Config": {"ExposedPorts": {"8000/tcp": {}}}}
    fake_container = MagicMock()
    fake_container.id = "fakecontaineridfakecontainerid"
    fake_container.status = "exited"  # crashed immediately after starting
    fake_container.attrs = {
        "NetworkSettings": {"Ports": {"8000/tcp": [{"HostPort": "34567"}]}},
        "State": {"ExitCode": 1},
    }
    fake_container.logs.return_value = b"boom"
    fake_client = MagicMock()
    fake_client.images.build.return_value = (fake_image, iter([]))
    fake_client.containers.run.return_value = fake_container
    fake_client.containers.get.return_value = fake_container

    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr("app.analysis.sandbox.cleanup.get_docker_client", lambda: fake_client)

    headers, _ = register_user()
    project = _create_dockerfile_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"  # a crash is a finding, not a pipeline failure

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    signals = report["signals"]
    assert signals["criticalFindingsCount"] >= 1
    assert signals["deploymentConfidence"] == 40  # scoring_profile_v1.yaml's critical_findings_cap
    assert signals["validationStatus"] == "Not Ready"
    assert any(r["severity"] == "critical" for r in report["recommendations"])


def test_github_source_job_completes_with_empty_not_fabricated_summaries(client, register_user, monkeypatch):
    """The existing GitHub-source fixture (used by every other Phase 2-4
    test) has nothing to scan — nothing is cloned yet. Confirms it still
    completes successfully rather than crashing, with honestly-null
    summaries instead of a fabricated result."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"
    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert "No source available" in stages_by_name["static_analysis"]["detail"]
    assert "No source available" in stages_by_name["dependency_validation"]["detail"]

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report["staticAnalysis"] is None
    assert report["dependencies"] is None


def test_pipeline_stage_failure_marks_job_and_stage_failed(client, register_user, monkeypatch):
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)

    original_complete_stage = tasks_module.ValidationJobService.complete_stage

    def _boom(db, job_id, stage, detail):
        if stage == PipelineStage.SANDBOX_EXECUTION:
            raise RuntimeError("simulated stub failure")
        return original_complete_stage(db, job_id, stage, detail)

    monkeypatch.setattr(tasks_module.ValidationJobService, "complete_stage", staticmethod(_boom))

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "failed"

    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert stages_by_name["sandbox_execution"]["status"] == "failed"
    # fail_stage() sets `error` (now surfaced on StageEventOut so the
    # progress UI can show what went wrong) but never `detail`.
    assert stages_by_name["sandbox_execution"]["detail"] is None
    assert stages_by_name["sandbox_execution"]["error"] == "simulated stub failure"
    assert stages_by_name["runtime_analysis"]["status"] == "pending"
    assert stages_by_name["report_generated"]["status"] == "pending"


def test_sandbox_infra_outage_does_not_fail_the_whole_analysis(client, register_user, monkeypatch):
    """AIRS's own Docker environment being unavailable is not the
    uploaded project's fault — it must degrade the runtime evidence to
    "not assessed" and still produce a report from the static/dependency
    evidence, never throw the whole analysis away as FAILED."""
    import docker.errors

    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr("app.analysis.dependencies.osv.httpx.Client", _FakeOSVClient)

    def _no_docker(*_a, **_kw):
        raise docker.errors.DockerException("Error while fetching server API version: connection refused")

    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", _no_docker)
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", _no_docker)

    headers, _ = register_user()
    project = _create_dockerfile_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed", response
    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert stages_by_name["sandbox_execution"]["status"] == "completed"
    assert "environment was unavailable" in stages_by_name["sandbox_execution"]["detail"]
    assert stages_by_name["report_generated"]["status"] == "completed"

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report is not None
    # Runtime never actually ran — its signals must be honestly null, not
    # a fabricated pass.
    assert report["signals"]["runtimeStability"] is None
    assert report["runtimeAnalysis"] is None


def test_ai_explanation_persists_and_links_to_the_correct_report(client, register_user, monkeypatch):
    """Proves the FK-ordering design in generate_report_task's docstring
    actually works end to end: ai_explanation_task computes and stashes
    the result via AnalysisResult (no report exists yet at that point),
    and generate_report_task turns it into a real AIExplanation row
    linked to the report it just created."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(
        tasks_module,
        "get_ai_explanation_provider",
        lambda: _FakeAIProvider(summary="Looks solid overall.", prioritized=["Some finding"]),
    )

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report["aiExplanation"] == "Looks solid overall."

    db = TestingSessionLocal()
    try:
        rows = db.query(AIExplanation).filter(AIExplanation.report_id == response["reportId"]).all()
        assert len(rows) == 1
        assert rows[0].status == AIExplanationStatus.OK
        assert rows[0].output_text == "Looks solid overall."
        assert rows[0].model_name == tasks_module.settings.anthropic_model
        assert rows[0].prompt_template_version == tasks_module.settings.ai_prompt_template_version
        assert rows[0].error is None
        assert rows[0].input_payload is not None
    finally:
        db.close()


def test_ai_explanation_provider_failure_does_not_fail_the_job(client, register_user, monkeypatch):
    """AI failure must never look like a validation failure — the job
    still passes, the report is still generated, and the report carries
    a deterministic fallback string plus an AIExplanation row recording
    the real failure for audit purposes."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(
        tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider(exc=AIExplanationError("simulated provider failure"))
    )

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"
    assert response["reportId"] is not None
    stages_by_name = {s["stage"]: s for s in response["stages"]}
    assert stages_by_name["ai_explanation"]["status"] == "completed"

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report["aiExplanation"] == "AI summary unavailable — see findings below."

    db = TestingSessionLocal()
    try:
        rows = db.query(AIExplanation).filter(AIExplanation.report_id == response["reportId"]).all()
        assert len(rows) == 1
        assert rows[0].status == AIExplanationStatus.ERROR
        assert rows[0].error == "simulated provider failure"
    finally:
        db.close()


def test_ai_explanation_missing_api_key_completes_gracefully(client, register_user, monkeypatch):
    """Exercises the real (unmocked) AnthropicExplanationProvider's
    missing-key path — it must raise before any network call, so this
    is safe to run without mocking the Anthropic client at all."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(tasks_module.settings, "anthropic_api_key", None)

    headers, _ = register_user()
    project = _create_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report["aiExplanation"] == "AI summary unavailable — see findings below."

    db = TestingSessionLocal()
    try:
        rows = db.query(AIExplanation).filter(AIExplanation.report_id == response["reportId"]).all()
        assert len(rows) == 1
        assert rows[0].status == AIExplanationStatus.ERROR
        assert "ANTHROPIC_API_KEY" in (rows[0].error or "")
    finally:
        db.close()


def _create_unsupported_stack_zip_project(client, headers, name="Askverse-like"):
    """A project in a language AIRS has no analyzer for (Go) — no .py /
    .js / .ts files, no requirements.txt, no Dockerfile. The false-100
    defect this test guards against: nothing measured must never become
    a confident score."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("main.go", 'package main\n\nfunc main() {\n\tprintln("hi")\n}\n')
        zf.writestr("go.mod", "module example.com/app\n\ngo 1.22\n")
        zf.writestr("README.md", "# app\n")
    return client.post(
        "/projects", headers=headers, data={"name": name}, files={"file": ("project.zip", buf.getvalue(), "application/zip")}
    ).json()


def test_unsupported_tech_stack_produces_insufficient_evidence_not_production_ready(client, register_user, monkeypatch):
    """Regression test for the Askverse false-100 defect: a real
    project with zero files any supported analyzer can use, zero
    dependencies, and no Dockerfile must never reach a numeric
    deploymentConfidence or "Production Ready" — it previously did,
    scoring 100/100/Production Ready purely because nothing was there
    to find, not because anything was verified clean."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    headers, _ = register_user()
    project = _create_unsupported_stack_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert response["outcome"] == "passed"  # the pipeline itself succeeds — this is not a pipeline failure

    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    signals = report["signals"]
    assert signals["deploymentConfidence"] is None
    assert signals["validationStatus"] == "Insufficient Evidence"
    assert signals["securityScore"] is None
    assert signals["architectureHealth"] is None
    assert signals["maintainability"] is None
    assert report["staticAnalysis"]["filesScanned"] == 0
    assert report["staticAnalysis"]["coverage"] in ("no_coverage", "unsupported")
    # The report must explicitly say the language is unsupported, not just show a blank.
    langs = report["staticAnalysis"].get("languages", [])
    assert any(lang["outcome"] == "unsupported" for lang in langs)
    assert report["dependencies"]["coverage"] == "no_coverage"

    # The Project row's denormalized fields must reflect this too, not stay stale/None-by-omission.
    project_after = client.get(f"/projects/{project['id']}", headers=headers).json()
    assert project_after["deploymentConfidence"] is None
    assert project_after["latestValidationStatus"] == "Insufficient Evidence"


def test_project_denormalized_score_syncs_after_a_real_completed_report(client, register_user, monkeypatch):
    """Regression test for the confirmed gap where
    ValidationJobService.complete_job() never passed deployment_confidence/
    validation_status/cloud_cost_risk through to
    ProjectService.update_latest_run() — Project.deploymentConfidence and
    latestValidationStatus stayed None forever, even for a real completed
    report with a real score."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr("app.analysis.dependencies.osv.httpx.Client", _FakeOSVClient)
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    headers, _ = register_user()
    project = _create_zip_project(client, headers)

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}", headers=headers).json()
    report = client.get(f"/reports/{response['reportId']}", headers=headers).json()
    assert report["signals"]["deploymentConfidence"] is not None  # confirm this is a real, non-trivial score

    project_after = client.get(f"/projects/{project['id']}", headers=headers).json()
    assert project_after["deploymentConfidence"] == report["signals"]["deploymentConfidence"]
    assert project_after["latestValidationStatus"] == report["signals"]["validationStatus"]
