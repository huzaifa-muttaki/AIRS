def test_dashboard_summary_with_no_projects(client, register_user):
    headers, _ = register_user()
    response = client.get("/dashboard/summary", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["primaryProjectId"] is None
    assert body["recentProjects"] == []
    assert body["signals"]["deploymentConfidence"] is None  # not fabricated
    assert body["topFindings"] == []


def test_dashboard_summary_lists_recent_projects(client, register_user):
    headers, _ = register_user()
    client.post("/projects", headers=headers, data={"name": "P1", "source": "github", "sourceRef": "x/1"})
    client.post("/projects", headers=headers, data={"name": "P2", "source": "github", "sourceRef": "x/2"})

    response = client.get("/dashboard/summary", headers=headers)
    assert response.status_code == 200
    names = [p["name"] for p in response.json()["recentProjects"]]
    assert set(names) == {"P1", "P2"}


def test_dashboard_summary_reflects_a_real_completed_report(client, register_user, monkeypatch):
    """No existing test covered a dashboard summary built from a project
    with a real, populated report — this is Phase 7's first real end to
    end proof that /dashboard/summary picks up genuinely-computed
    signals, not just the empty/no-projects case."""
    import io
    import zipfile

    import httpx

    from tests.conftest import TestingSessionLocal
    import app.worker.tasks as tasks_module
    from app.worker.celery_app import celery_app

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(tasks_module.settings, "pipeline_stub_stage_delay_seconds", 0.0)

    class _FakeOSVResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"vulns": [{"id": "GHSA-test", "summary": "simulated"}]}]}

    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: _FakeOSVResponse())

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("main.py", "import os\n\n\ndef f():\n    x = 1\n    return 2\n")
        zf.writestr("requirements.txt", "badpkg==1.0.0\n")

    headers, _ = register_user()
    project = client.post(
        "/projects", headers=headers, data={"name": "Dashboard Target"}, files={"file": ("p.zip", buf.getvalue(), "application/zip")}
    ).json()

    celery_app.conf.task_always_eager = True
    try:
        job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()
    finally:
        celery_app.conf.task_always_eager = False

    validation_response = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert validation_response["outcome"] == "passed"

    response = client.get("/dashboard/summary", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["primaryProjectId"] == project["id"]
    assert body["signals"]["deploymentConfidence"] is not None
    assert 0 <= body["signals"]["deploymentConfidence"] <= 100
    assert body["signals"]["validationStatus"] is not None
