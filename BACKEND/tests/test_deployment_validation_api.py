"""
Full-stack Deployment Validation Engine test: real upload -> real
existing pipeline -> real Project Understanding detection -> real
Deployment Validation Engine -> real API retrieval. Everything runs
through task_always_eager=True (same pattern test_worker.py/
test_project_profile_api.py already established), against a
Docker-free CLI fixture so this exercises the genuine engine end to
end without needing Docker in the unit suite — every check that would
need Docker (B2/C1/D2/E1/F1/G1/G2) legitimately resolves to
NOT_APPLICABLE/NOT_ASSESSED for a manifest-less, Dockerfile-less CLI
script, which is itself real evidence this test asserts on.
"""

import io
import zipfile

import httpx

from app.worker.celery_app import celery_app


class _FakeAIProvider:
    def explain(self, explanation_input):
        from app.analysis.ai.explanation_provider import ExplanationOutput

        return ExplanationOutput(summary="ok", prioritized_findings=[])


class _FakeOSVResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {"results": []}


def _build_cli_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "app.py",
            "import argparse\n\n"
            "def main():\n"
            "    parser = argparse.ArgumentParser()\n"
            "    parser.parse_args()\n\n"
            "if __name__ == '__main__':\n"
            "    main()\n",
        )
    return buf.getvalue()


def _run_full_pipeline(client, headers, monkeypatch):
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: _FakeOSVResponse())
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    celery_app.conf.task_always_eager = True
    try:
        # Eager mode must already be on for the upload itself — that's
        # what runs detect_project_profile_task synchronously, and
        # without a real ProjectProfile row, deployment validation has
        # nothing to plan against later.
        project = client.post(
            "/projects",
            headers=headers,
            data={"name": "cli-deployment-validation"},
            files={"file": ("project.zip", io.BytesIO(_build_cli_zip()), "application/zip")},
        ).json()
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    return project, job


def test_deployment_readiness_available_after_pipeline_completes(client, register_user, monkeypatch):
    headers, _ = register_user()
    project, job = _run_full_pipeline(client, headers, monkeypatch)

    response = client.get(f"/validation/{job['id']}/deployment-readiness", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["jobId"] == job["id"]
    assert body["projectId"] == project["id"]
    assert body["engineVersion"] == "v2"
    assert body["verdict"] in ("ready", "conditionally_ready", "not_ready", "insufficient_evidence")
    assert len(body["checks"]) == 16

    checks_by_id = {c["checkId"]: c for c in body["checks"]}

    # A real Python CLI with no manifest, no tests, no Docker — every
    # one of these must be a real, evidence-based non-PASS state, never
    # silently defaulted to "pass".
    assert checks_by_id["structure.entry_point"]["status"] == "pass"  # app.py really exists
    assert checks_by_id["structure.static_assets"]["status"] == "not_applicable"  # not a static HTML component
    assert checks_by_id["dependencies.install"]["status"] == "not_applicable"
    assert checks_by_id["build.build"]["status"] == "not_applicable"
    assert checks_by_id["build.typecheck"]["status"] == "not_applicable"  # typecheck is TypeScript-only
    assert checks_by_id["tests.execution"]["status"] == "not_applicable"
    # A CLI has no HTTP startup to verify — NOT_APPLICABLE, not a
    # blocking NOT_ASSESSED. (A non-Docker *web* app would now be
    # actually started and probed — see
    # test_deployment_checks.py::test_non_docker_startup_*.)
    assert checks_by_id["startup.startup"]["status"] == "not_applicable"
    assert checks_by_id["health.health_check"]["status"] == "not_applicable"  # CLI, not HTTP-shaped
    assert checks_by_id["docker.build"]["status"] == "not_applicable"
    assert checks_by_id["docker.container_startup"]["status"] == "not_applicable"
    # No .env/.env.example in this fixture → nothing to check → NOT_APPLICABLE
    # (a permanent NOT_ASSESSED here is what used to make READY unreachable
    # for every project).
    assert checks_by_id["configuration.environment"]["status"] == "not_applicable"
    assert checks_by_id["configuration.environment"]["blocking"] is False

    # None of these ever silently became "pass" without applicable evidence.
    for check_id in ("dependencies.install", "build.build", "tests.execution", "docker.build", "docker.container_startup"):
        assert checks_by_id[check_id]["applicable"] is False

    # M4: the language-neutral readiness score is on the matrix. For this
    # bare CLI (no deps, no build, no runtime) AIRS has too little
    # evidence for a number — it says so rather than inventing one.
    readiness = body["readiness"]
    assert readiness is not None
    assert readiness["modelVersion"] == "rs-1"
    assert readiness["state"] == "insufficient_evidence"
    assert readiness["score"] is None
    assert {d["key"] for d in readiness["dimensions"]} >= {"build", "runtime", "security"}


def test_latest_deployment_readiness_by_project(client, register_user, monkeypatch):
    headers, _ = register_user()
    project, job = _run_full_pipeline(client, headers, monkeypatch)

    response = client.get(f"/projects/{project['id']}/deployment-readiness/latest", headers=headers)
    assert response.status_code == 200
    assert response.json()["jobId"] == job["id"]


def test_history_carries_the_deployment_verdict(client, register_user, monkeypatch):
    """The history listing surfaces the evidence-based Deployment
    Validation verdict as the headline column, not just the weighted
    score."""
    headers, _ = register_user()
    _project, job = _run_full_pipeline(client, headers, monkeypatch)

    entries = client.get("/validation", headers=headers).json()
    entry = next(e for e in entries if e["id"] == job["id"])
    assert entry["deploymentVerdict"] in (
        "ready",
        "conditionally_ready",
        "not_ready",
        "insufficient_evidence",
    )


def test_deployment_readiness_ownership_is_enforced(client, register_user, monkeypatch):
    headers_a, _ = register_user(email="deploy-owner-a@example.com")
    headers_b, _ = register_user(email="deploy-owner-b@example.com")

    _, job = _run_full_pipeline(client, headers_a, monkeypatch)

    assert client.get(f"/validation/{job['id']}/deployment-readiness", headers=headers_a).status_code == 200
    response = client.get(f"/validation/{job['id']}/deployment-readiness", headers=headers_b)
    assert response.status_code == 404


def test_deployment_readiness_before_pipeline_runs_is_404(client, register_user):
    """A job created without eager execution never actually reaches
    generate_report_task in this test process (no real worker is
    consuming the queue) — a real, expected "not yet", not a fabricated
    matrix."""
    headers, _ = register_user()
    project = client.post(
        "/projects",
        headers=headers,
        data={"name": "not-yet-run"},
        files={"file": ("project.zip", io.BytesIO(_build_cli_zip()), "application/zip")},
    ).json()
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    response = client.get(f"/validation/{job['id']}/deployment-readiness", headers=headers)
    assert response.status_code == 404


def test_no_secrets_in_persisted_evidence(client, register_user, monkeypatch, tmp_path):
    """Even with an .env.example present, evidence must never contain
    variable values — only the boolean detection state."""
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)
    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: _FakeOSVResponse())
    monkeypatch.setattr(tasks_module, "get_ai_explanation_provider", lambda: _FakeAIProvider())

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app.py", "if __name__ == '__main__':\n    pass\n")
        zf.writestr(".env.example", "DATABASE_URL=postgres://user:SUPER_SECRET_PASSWORD@host/db\nAPI_KEY=sk-real-secret-value\n")

    headers, _ = register_user()
    celery_app.conf.task_always_eager = True
    try:
        project = client.post(
            "/projects",
            headers=headers,
            data={"name": "env-project"},
            files={"file": ("project.zip", buf.getvalue(), "application/zip")},
        ).json()
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    response = client.get(f"/validation/{job['id']}/deployment-readiness", headers=headers)
    body_text = response.text
    assert "SUPER_SECRET_PASSWORD" not in body_text
    assert "sk-real-secret-value" not in body_text
    assert "postgres://" not in body_text  # no value fragments at all

    env_check = next(c for c in response.json()["checks"] if c["checkId"] == "configuration.environment")
    ev = env_check["evidence"]
    # M3-F: evidence now carries variable NAMES (never values) and counts.
    assert ev["configurationDocumented"] is True
    assert "DATABASE_URL" in ev["declaredNotReferenced"] and "API_KEY" in ev["declaredNotReferenced"]
    import json as _json

    assert "SUPER_SECRET" not in _json.dumps(ev) and "sk-real" not in _json.dumps(ev)
