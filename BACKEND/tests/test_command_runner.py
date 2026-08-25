"""
Docker is mocked here exactly as tests/test_sandbox.py does — real
container lifecycle for command_runner.py is verified manually as part
of the end-to-end check, not in the unit suite. force_remove_container
itself is mocked at the point command_runner.py calls it (same pattern
test_sandbox.py uses for runner.py), not re-derived through a second
layer of fake Docker client. See that file's own docstring for why
("tests run anywhere, no Docker").
"""

import io
import tarfile
import time
from unittest.mock import MagicMock

import docker.errors

from app.analysis.sandbox.command_runner import CommandWorkspace, WorkspaceStartError, image_for_language


def test_image_for_language_python():
    assert image_for_language("Python") == "python:3.12-slim"


def test_image_for_language_javascript_and_typescript():
    assert image_for_language("JavaScript") == "node:20-slim"
    assert image_for_language("TypeScript") == "node:20-slim"


def test_image_for_language_unsupported_returns_none():
    assert image_for_language("Go") is None
    assert image_for_language(None) is None


def _fake_exec_result(exit_code, stdout=b"", stderr=b""):
    result = MagicMock()
    result.exit_code = exit_code
    result.output = (stdout, stderr)
    return result


def _patch_docker(monkeypatch, fake_client, removed: list):
    monkeypatch.setattr("app.analysis.sandbox.command_runner.get_docker_client", lambda: fake_client)
    monkeypatch.setattr("app.analysis.sandbox.command_runner.ensure_sandbox_network", lambda: None)
    monkeypatch.setattr(
        "app.analysis.sandbox.command_runner.force_remove_container", lambda cid: removed.append(cid)
    )


def test_workspace_start_puts_archive_pre_owned_by_sandbox_user(monkeypatch, tmp_path):
    """Regression: no root exec_run is used to set up the workspace at
    all — ownership is baked into the tar itself (see command_runner.py's
    module docstring for why: the container's cap_drop=["ALL"] also
    drops CAP_CHOWN, so a root `chown -R` would silently fail and leave
    every file root-owned, breaking any command that needs to write into
    /workspace — npm install, Maven/Gradle builds, pytest's cache dir)."""
    (tmp_path / "app.py").write_text("print('hi')\n")

    fake_container = MagicMock()
    fake_container.id = "container-abc"
    fake_client = MagicMock()
    fake_client.containers.run.return_value = fake_container
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    with CommandWorkspace("python:3.12-slim", tmp_path) as ws:
        assert ws.container is fake_container

    root_calls = [c for c in fake_container.exec_run.call_args_list if c.kwargs.get("user") == "root"]
    assert len(root_calls) == 0  # no exec_run at all is needed to set up the workspace now
    fake_container.put_archive.assert_called_once()
    put_archive_args = fake_container.put_archive.call_args
    assert put_archive_args.args[0] == "/"  # extracted at root so the tar's own "workspace" entry is created fresh

    tar_bytes = put_archive_args.args[1]
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as tar:
        members = tar.getmembers()
        assert all(m.uid == 1000 and m.gid == 1000 for m in members)
        assert any(m.name == "workspace/app.py" for m in members)

    assert removed == ["container-abc"]


def test_workspace_start_raises_on_docker_api_error(monkeypatch, tmp_path):
    fake_client = MagicMock()
    fake_client.containers.run.side_effect = docker.errors.APIError("no daemon")
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    try:
        with CommandWorkspace("python:3.12-slim", tmp_path):
            pass
        assert False, "expected WorkspaceStartError"
    except WorkspaceStartError:
        pass


def test_run_executes_as_non_root_sandbox_user_and_captures_output(monkeypatch, tmp_path):
    fake_container = MagicMock()
    fake_container.id = "container-abc"
    fake_container.exec_run.return_value = _fake_exec_result(0, stdout=b"installed ok\n", stderr=b"")
    fake_client = MagicMock()
    fake_client.containers.run.return_value = fake_container
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    with CommandWorkspace("python:3.12-slim", tmp_path) as ws:
        result = ws.run(["pip", "install", "-r", "requirements.txt"])

    assert result.exit_code == 0
    assert "installed ok" in result.stdout
    assert result.timed_out is False

    non_root_calls = [c for c in fake_container.exec_run.call_args_list if c.kwargs.get("user") == "1000:1000"]
    assert len(non_root_calls) == 1
    assert non_root_calls[0].kwargs["workdir"] == "/workspace"
    assert non_root_calls[0].kwargs["environment"] == {"HOME": "/tmp"}  # pip/npm need a writable HOME


def test_run_captures_nonzero_exit_code_and_stderr(monkeypatch, tmp_path):
    fake_container = MagicMock()
    fake_container.id = "container-abc"
    fake_container.exec_run.return_value = _fake_exec_result(1, stdout=b"", stderr=b"ModuleNotFoundError\n")
    fake_client = MagicMock()
    fake_client.containers.run.return_value = fake_container
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    with CommandWorkspace("python:3.12-slim", tmp_path) as ws:
        result = ws.run(["pytest"])

    assert result.exit_code == 1
    assert "ModuleNotFoundError" in result.stderr


def test_run_enforces_timeout_and_removes_container(monkeypatch, tmp_path):
    fake_container = MagicMock()
    fake_container.id = "container-abc"

    def _slow_exec_run(*args, **kwargs):
        time.sleep(1.0)  # longer than the test's 0.05s timeout below
        return _fake_exec_result(0)

    fake_container.exec_run.side_effect = _slow_exec_run
    fake_client = MagicMock()
    fake_client.containers.run.return_value = fake_container
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    with CommandWorkspace("python:3.12-slim", tmp_path) as ws:
        result = ws.run(["sleep", "999"], timeout_seconds=0.05)

    assert result.timed_out is True
    assert result.exit_code is None
    # Container was still force-removed on __exit__ despite the hung exec.
    assert removed == ["container-abc"]


def test_no_secrets_or_host_env_passed_to_workspace_container(monkeypatch, tmp_path):
    fake_container = MagicMock()
    fake_container.id = "container-abc"
    fake_client = MagicMock()
    fake_client.containers.run.return_value = fake_container
    removed = []
    _patch_docker(monkeypatch, fake_client, removed)

    with CommandWorkspace("python:3.12-slim", tmp_path):
        pass

    _, kwargs = fake_client.containers.run.call_args
    assert kwargs["environment"] == {}
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["network"] == "airs-sandbox-internal"
    assert "read_only" not in kwargs  # deliberate divergence from SandboxRunner — see module docstring
