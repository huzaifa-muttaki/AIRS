"""
Docker itself is mocked here — building/running real containers in
every pytest run would require Docker wherever tests run, breaking the
"tests run anywhere, no Docker" principle every phase has preserved so
far (same resolution Phase 5 used for OSV: mock the boundary, not the
logic). Real container lifecycle is verified manually — see
BACKEND/README.md.
"""

from pathlib import Path
from unittest.mock import MagicMock

import docker.errors

from app.analysis.sandbox.builder import build_image
from app.analysis.sandbox.cleanup import force_remove_container
from app.analysis.sandbox.runner import SandboxRunner


def _write_dockerfile(tmp_path: Path, content: str = "FROM scratch\nEXPOSE 8000\n"):
    (tmp_path / "Dockerfile").write_text(content)


def test_build_image_skips_when_no_dockerfile(tmp_path):
    result = build_image(tmp_path)
    assert result.status == "skipped"
    assert "No Dockerfile" in result.reason


def test_build_image_skips_compose_only_projects(tmp_path):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    result = build_image(tmp_path)
    assert result.status == "skipped"
    assert "compose" in result.reason.lower()


def test_build_image_success_with_single_exposed_port(tmp_path, monkeypatch):
    _write_dockerfile(tmp_path)
    fake_image = MagicMock()
    fake_image.id = "sha256:fakeimage"
    fake_image.attrs = {"Config": {"ExposedPorts": {"8000/tcp": {}}}}
    fake_client = MagicMock()
    fake_client.images.build.return_value = (fake_image, iter([]))
    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", lambda: fake_client)

    result = build_image(tmp_path)
    assert result.status == "ok"
    assert result.image_id == "sha256:fakeimage"
    assert result.exposed_port == 8000


def test_build_image_skips_when_ports_ambiguous(tmp_path, monkeypatch):
    _write_dockerfile(tmp_path)
    fake_image = MagicMock()
    fake_image.attrs = {"Config": {"ExposedPorts": {"8000/tcp": {}, "9000/tcp": {}}}}
    fake_client = MagicMock()
    fake_client.images.build.return_value = (fake_image, iter([]))
    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", lambda: fake_client)

    result = build_image(tmp_path)
    assert result.status == "skipped"
    assert "single exposed port" in result.reason


def test_build_image_reports_build_errors_without_raising(tmp_path, monkeypatch):
    _write_dockerfile(tmp_path)
    fake_client = MagicMock()
    fake_client.images.build.side_effect = docker.errors.BuildError(
        "bad Dockerfile syntax", build_log=iter([{"stream": "boom"}])
    )
    monkeypatch.setattr("app.analysis.sandbox.builder.get_docker_client", lambda: fake_client)

    result = build_image(tmp_path)
    assert result.status == "error"


def _fake_running_container(container_id="abc123", host_port="34567"):
    container = MagicMock()
    container.id = container_id
    container.status = "running"
    container.attrs = {"NetworkSettings": {"Ports": {"8000/tcp": [{"HostPort": host_port}]}}}
    return container


def test_runner_calls_started_callback_before_health_check(monkeypatch):
    container = _fake_running_container()
    fake_client = MagicMock()
    fake_client.containers.run.return_value = container
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr(SandboxRunner, "_wait_for_health", lambda self, port: True)

    started_ids = []
    result = SandboxRunner().start("sha256:fake", 8000, on_container_started=started_ids.append)

    assert started_ids == ["abc123"]
    assert result.status == "ok"
    assert result.container_id == "abc123"
    assert result.host_port == 34567


def test_runner_removes_container_when_unhealthy(monkeypatch):
    container = _fake_running_container()
    fake_client = MagicMock()
    fake_client.containers.run.return_value = container
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr(SandboxRunner, "_wait_for_health", lambda self, port: False)

    removed = {}
    monkeypatch.setattr(
        "app.analysis.sandbox.runner.force_remove_container", lambda cid: removed.setdefault("id", cid)
    )

    result = SandboxRunner().start("sha256:fake", 8000)
    assert result.status == "unhealthy"
    assert removed["id"] == "abc123"


def test_runner_removes_container_on_crash(monkeypatch):
    container = _fake_running_container()
    container.status = "exited"
    container.attrs["State"] = {"ExitCode": 1}
    container.logs.return_value = b"crash log"
    fake_client = MagicMock()
    fake_client.containers.run.return_value = container
    monkeypatch.setattr("app.analysis.sandbox.runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr(SandboxRunner, "_wait_for_health", lambda self, port: True)

    removed = {}
    monkeypatch.setattr(
        "app.analysis.sandbox.runner.force_remove_container", lambda cid: removed.setdefault("id", cid)
    )

    result = SandboxRunner().start("sha256:fake", 8000)
    assert result.status == "crashed"
    assert result.exit_code == 1
    assert removed["id"] == "abc123"


def test_force_remove_container_is_noop_if_already_gone(monkeypatch):
    fake_client = MagicMock()
    fake_client.containers.get.side_effect = docker.errors.NotFound("gone")
    monkeypatch.setattr("app.analysis.sandbox.cleanup.get_docker_client", lambda: fake_client)

    force_remove_container("whatever")  # must not raise


def test_janitor_sweep_removes_only_old_containers(monkeypatch):
    import app.worker.tasks as tasks_module
    from datetime import datetime, timedelta, timezone

    old_container = MagicMock()
    old_container.id = "old-one"
    old_container.attrs = {"Created": (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()}
    fresh_container = MagicMock()
    fresh_container.id = "fresh-one"
    fresh_container.attrs = {"Created": datetime.now(timezone.utc).isoformat()}

    fake_client = MagicMock()
    fake_client.containers.list.return_value = [old_container, fresh_container]
    monkeypatch.setattr(tasks_module, "get_docker_client", lambda: fake_client)

    removed = []
    monkeypatch.setattr(tasks_module, "force_remove_container", removed.append)

    result = tasks_module.janitor_sweep_task()
    assert result["removed"] == ["old-one"]
