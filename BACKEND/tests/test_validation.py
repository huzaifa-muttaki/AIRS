from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.models.enums import JobStatus, StageStatus
from app.models.validation_job import ValidationJob


def _backdate_job(db_session, job_id: str, *, hours: float = 2.0) -> None:
    """Push every progress timestamp on a job far enough into the past
    that the stall watchdog considers it dead."""
    past = datetime.now(timezone.utc) - timedelta(hours=hours)
    job = db_session.get(ValidationJob, job_id)
    job.started_at = past
    for stage in job.stages:
        if stage.started_at is not None:
            stage.started_at = past
        if stage.completed_at is not None:
            stage.completed_at = past
    db_session.commit()


def _create_project(client, headers, name="Validation Target"):
    return client.post(
        "/projects", headers=headers, data={"name": name, "source": "github", "sourceRef": "x/y"}
    ).json()


@pytest.fixture(autouse=True)
def mock_pipeline_dispatch(monkeypatch):
    """These tests exercise the create/get/cancel/list surface, not
    actual pipeline execution (that's tests/test_worker.py's job) — so
    dispatch is mocked rather than left to hit a real Redis broker. This
    also keeps the pre-existing "job is still at queued right after
    create" assertions true: a real eager-mode run would otherwise race
    the whole 8-stage chain to completion inside the same request."""
    fake_result = MagicMock()
    fake_result.id = "fake-task-id"
    monkeypatch.setattr("app.api.validation.run_pipeline.delay", MagicMock(return_value=fake_result))
    return fake_result


def test_start_validation_creates_job_with_stages(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)

    response = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert response.status_code == 202, response.text
    job = response.json()

    assert job["projectId"] == project["id"]
    assert job["currentStage"] == "queued"
    assert job["outcome"] is None
    assert len(job["stages"]) == 9  # TRACKABLE_STAGES in validation_job_service.py
    assert job["stages"][0]["stage"] == "queued"
    assert job["stages"][0]["status"] == "in_progress"
    assert job["stages"][1]["status"] == "pending"


def test_start_validation_without_upload_fails(client, register_user):
    """A project exists but (in this test) has no ProjectFile — can't
    happen through the real API since creation always attaches a file,
    so this instead proves the 404/422 path for a project that isn't
    the caller's."""
    headers, _ = register_user()
    response = client.post("/projects/does-not-exist/validation", headers=headers)
    assert response.status_code == 404


def test_get_validation_job(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)
    created = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    response = client.get(f"/validation/{created['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_get_nonexistent_job_returns_404(client, register_user):
    headers, _ = register_user()
    response = client.get("/validation/does-not-exist", headers=headers)
    assert response.status_code == 404


def test_validation_job_ownership_is_enforced(client, register_user):
    headers_a, _ = register_user(email="job-owner-a@example.com")
    headers_b, _ = register_user(email="job-owner-b@example.com")

    project = _create_project(client, headers_a)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers_a).json()

    response = client.get(f"/validation/{job['id']}", headers=headers_b)
    assert response.status_code == 404


def test_cancel_validation_job(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    response = client.post(f"/validation/{job['id']}/cancel", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "cancelled"


def test_cancel_already_terminal_job_returns_409(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    client.post(f"/validation/{job['id']}/cancel", headers=headers)
    second_cancel = client.post(f"/validation/{job['id']}/cancel", headers=headers)
    assert second_cancel.status_code == 409


def test_only_one_active_job_per_project(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)

    first = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert first.status_code == 202

    second = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert second.status_code == 409


def test_stalled_job_is_force_failed_on_read(client, register_user, db_session):
    """A job whose worker died mid-run must not stay RUNNING forever
    behind a frozen progress bar — reading it after the stall window
    force-fails it with an explanatory error."""
    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    _backdate_job(db_session, job["id"])

    fetched = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert fetched["outcome"] == "failed"
    failed_stage = next(s for s in fetched["stages"] if s["status"] == "failed")
    assert "stopped responding" in failed_stage["error"].lower()

    job_row = db_session.get(ValidationJob, job["id"])
    assert job_row.status == JobStatus.FAILED


def test_stalled_job_no_longer_blocks_a_new_run(client, register_user, db_session):
    headers, _ = register_user()
    project = _create_project(client, headers)
    first = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    _backdate_job(db_session, first["id"])

    second = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert second.status_code == 202, second.text


def test_healthy_in_progress_job_is_not_touched_by_the_watchdog(client, register_user, db_session):
    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    # Recent activity — nothing should change.
    fetched = client.get(f"/validation/{job['id']}", headers=headers).json()
    assert fetched["outcome"] is None
    assert db_session.get(ValidationJob, job["id"]).status == JobStatus.RUNNING


def test_broker_unavailable_returns_503_and_fails_the_job(client, register_user, db_session, monkeypatch):
    monkeypatch.setattr(
        "app.api.validation.run_pipeline.delay",
        MagicMock(side_effect=RuntimeError("broker unreachable")),
    )
    headers, _ = register_user()
    project = _create_project(client, headers)

    response = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert response.status_code == 503

    job = db_session.query(ValidationJob).filter(ValidationJob.project_id == project["id"]).first()
    assert job is not None and job.status == JobStatus.FAILED
    queued_stage = next(s for s in job.stages if s.status == StageStatus.FAILED)
    assert "broker" in queued_stage.error.lower() or "queue" in queued_stage.error.lower()


def test_start_validation_dispatches_pipeline_and_stores_task_id(client, register_user, db_session):
    headers, _ = register_user()
    project = _create_project(client, headers)

    response = client.post(f"/projects/{project['id']}/validation", headers=headers)
    assert response.status_code == 202
    job_id = response.json()["id"]

    job = db_session.get(ValidationJob, job_id)
    assert job.pipeline_task_id == "fake-task-id"


def test_cancel_calls_celery_revoke_with_stored_task_id(client, register_user, monkeypatch):
    mock_revoke = MagicMock()
    monkeypatch.setattr("app.worker.celery_app.celery_app.control.revoke", mock_revoke)

    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    response = client.post(f"/validation/{job['id']}/cancel", headers=headers)
    assert response.status_code == 200

    mock_revoke.assert_called_once_with("fake-task-id", terminate=True)


def test_cancel_dispatches_force_stop_container_task_for_active_sandbox(client, register_user, db_session, monkeypatch):
    mock_delay = MagicMock()
    monkeypatch.setattr("app.worker.tasks.force_stop_container_task.delay", mock_delay)

    headers, _ = register_user()
    project = _create_project(client, headers)
    job = client.post(f"/projects/{project['id']}/validation", headers=headers).json()

    job_row = db_session.get(ValidationJob, job["id"])
    job_row.active_container_id = "fake-container-id"
    db_session.commit()

    response = client.post(f"/validation/{job['id']}/cancel", headers=headers)
    assert response.status_code == 200

    mock_delay.assert_called_once_with("fake-container-id")

    db_session.refresh(job_row)
    assert job_row.active_container_id is None


def test_validation_history_lists_jobs(client, register_user):
    headers, _ = register_user()
    project = _create_project(client, headers)
    client.post(f"/projects/{project['id']}/validation", headers=headers)

    response = client.get("/validation", headers=headers)
    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 1
    assert entries[0]["projectId"] == project["id"]
    # A run that hasn't produced a report yet reports no score and its
    # real job status, rather than being flattened to "Not Ready · 0%".
    assert entries[0]["deploymentConfidence"] is None
    assert entries[0]["validationStatus"] is None
    assert entries[0]["jobStatus"] == "running"
