"""
Persistence + API serialization for the Project Understanding layer:
upload triggers detection (run synchronously here via
task_always_eager, the same pattern test_worker.py uses for the
existing pipeline), GET /projects/{id}/profile returns it, ownership is
enforced, and "not detected yet" is a real, distinct state (404) rather
than a fabricated empty profile.
"""

import io
import zipfile

from app.worker.celery_app import celery_app


def _build_fastapi_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app/main.py", "from fastapi import FastAPI\n\napp = FastAPI()\n")
        zf.writestr("requirements.txt", "fastapi==0.111.0\nuvicorn==0.30.0\n")
        zf.writestr("Dockerfile", "FROM python:3.12-slim\n")
    return buf.getvalue()


def _upload_with_detection(client, headers, monkeypatch, name="Detected Project"):
    from tests.conftest import TestingSessionLocal

    import app.worker.tasks as tasks_module

    monkeypatch.setattr(tasks_module, "SessionLocal", TestingSessionLocal)

    celery_app.conf.task_always_eager = True
    try:
        return client.post(
            "/projects",
            headers=headers,
            data={"name": name},
            files={"file": ("project.zip", io.BytesIO(_build_fastapi_zip()), "application/zip")},
        ).json()
    finally:
        celery_app.conf.task_always_eager = False


def test_profile_is_detected_and_persisted_after_upload(client, register_user, monkeypatch):
    headers, _ = register_user()
    project = _upload_with_detection(client, headers, monkeypatch)

    response = client.get(f"/projects/{project['id']}/profile", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["projectId"] == project["id"]
    assert body["primaryLanguage"] == "Python"
    assert body["framework"] == "FastAPI"
    assert body["projectType"] == "web_api"
    assert body["entryPoint"] == "app/main.py"
    assert body["dependencyManifest"] == "requirements.txt"
    assert body["dockerDetected"] is True
    assert body["detectionConfidence"] == "high"
    assert body["detectorVersion"]
    assert len(body["evidence"]) > 0
    # Evidence is real, per-property justification, not opaque booleans.
    framework_evidence = next(e for e in body["evidence"] if e["property"] == "framework")
    assert framework_evidence["value"] == "FastAPI"
    assert len(framework_evidence["evidence"]) > 0


def test_profile_not_yet_available_returns_404_not_a_fake_empty_profile(client, register_user):
    headers, _ = register_user()
    # A project created via a GitHub source ref has nothing to detect
    # from (not cloned in this phase) — no detection task is even
    # dispatched, so this must stay a real "not available", not zeros.
    project = client.post(
        "/projects", headers=headers, data={"name": "No Source", "source": "github", "sourceRef": "x/y"}
    ).json()

    response = client.get(f"/projects/{project['id']}/profile", headers=headers)
    assert response.status_code == 404


def test_profile_ownership_is_enforced(client, register_user, monkeypatch):
    headers_a, _ = register_user(email="profile-owner-a@example.com")
    headers_b, _ = register_user(email="profile-owner-b@example.com")

    project = _upload_with_detection(client, headers_a, monkeypatch, name="Owner A's Project")

    assert client.get(f"/projects/{project['id']}/profile", headers=headers_a).status_code == 200
    response = client.get(f"/projects/{project['id']}/profile", headers=headers_b)
    assert response.status_code == 404


def test_reupload_replaces_the_profile_in_place(client, register_user, monkeypatch):
    """One profile per project, not a growing history — re-detecting
    updates the existing row rather than creating a second one."""
    from tests.conftest import TestingSessionLocal
    from app.models.project_profile import ProjectProfile

    headers, _ = register_user()
    project = _upload_with_detection(client, headers, monkeypatch)

    db = TestingSessionLocal()
    try:
        count_before = db.query(ProjectProfile).filter(ProjectProfile.project_id == project["id"]).count()
    finally:
        db.close()
    assert count_before == 1

    # Re-detect against the same project id directly (simulating a
    # second upload cycle without needing a second /projects POST, since
    # a project's profile is keyed by project_id, not upload event).
    from app.analysis.profile.detector import ProjectProfileDetector
    from app.services.project_profile_service import ProjectProfileService
    import tempfile
    from pathlib import Path

    scratch = Path(tempfile.mkdtemp())
    (scratch / "main.py").write_text("print('hello')\n")

    db = TestingSessionLocal()
    try:
        result = ProjectProfileDetector().detect(scratch)
        ProjectProfileService.upsert(db, project["id"], result)
        count_after = db.query(ProjectProfile).filter(ProjectProfile.project_id == project["id"]).count()
    finally:
        db.close()

    assert count_after == 1  # still exactly one row, updated not duplicated

    response = client.get(f"/projects/{project['id']}/profile", headers=headers)
    assert response.json()["framework"] is None  # reflects the new, simpler detection result
