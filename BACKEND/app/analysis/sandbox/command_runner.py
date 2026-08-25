"""
CommandWorkspace — the Deployment Validation Engine's (Phase 2) one new
sandbox primitive: run a bounded sequence of commands (dependency
install, then build, then tests) against an uploaded project's files,
inside a single disposable, isolated container.

This is an EXTENSION of the existing sandbox architecture
(app/analysis/sandbox/), not a second one. It reuses, verbatim:
  - docker_client.get_docker_client() / ensure_sandbox_network()
  - cleanup.force_remove_container()
  - the same resource-limit settings SandboxRunner already uses
    (sandbox_memory_limit_mb, sandbox_pids_limit, sandbox_cpu_nano,
    sandbox_network_name)
  - the same "no AIRS secrets, ever" rule

What's genuinely new here, and why:
  - SandboxRunner starts a project's OWN built image as a long-lived
    service. CommandWorkspace starts an AIRS-provided base image
    (python:3.12-slim / node:20-slim, see Settings.deployment_validation_
    *_image) and injects the project's files into it — there is no
    project-supplied Dockerfile for most projects (Phase 1 shows Docker
    is only detected on a minority of uploads), and this phase must
    still be able to say something evidence-based about dependency
    install/build/test for those.
  - `read_only=True` is NOT used here (unlike SandboxRunner) because
    `pip install`/`npm install`/build tools genuinely need to write
    (node_modules, __pycache__, dist/) — this is the one place this
    module deliberately diverges from SandboxRunner, and only for that
    reason. Every other constraint (network isolation, capability
    dropping, resource limits, no secrets) is identical.
  - Non-root execution is still enforced for every command that touches
    project files: the uploaded project's files are placed into the
    container pre-owned by uid:gid 1000:1000 — baked directly into the
    tar's own metadata before `put_archive()`, not fixed up afterward
    via a root `chown`. That matters because the container is started
    with `cap_drop=["ALL"]`, which also drops CAP_CHOWN — even a
    `user="root"` exec_run cannot `chown` inside this container (Linux
    capability checks apply to UID 0 too once the capability is
    dropped). An earlier version of this module ran `mkdir` then
    `put_archive` then `chown -R ... user="root"`, and that chown
    silently failed every time (its exit code was never checked),
    leaving every extracted file root-owned; any command needing to
    *write* into /workspace (`npm install` creating node_modules,
    Maven/Gradle writing target/build output, pytest's own cache dir)
    then failed with a spurious EACCES that had nothing to do with the
    project itself. Embedding ownership in the tar sidesteps the
    capability requirement entirely — no root exec is needed at all.
"""

from __future__ import annotations

import io
import tarfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import docker.errors

from app.analysis.sandbox.cleanup import force_remove_container
from app.analysis.sandbox.docker_client import ensure_sandbox_network, get_docker_client
from app.core.config import get_settings

settings = get_settings()

WORKSPACE_DIR = "/workspace"
_SANDBOX_UID = "1000:1000"


@dataclass
class CommandResult:
    command: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool


class WorkspaceStartError(Exception):
    """The workspace container itself could not be started — distinct
    from any individual command failing once it's up."""


def image_for_language(primary_language: str | None) -> str | None:
    """Python, Node.js, and Java are supported in this phase — anything
    else returns None, and callers must treat that as NOT_ASSESSED
    rather than guessing a base image. Static HTML/CSS/JS needs no
    image at all (see StaticWebAdapter — every command it could produce
    is None, so this is never even reached for it). Must be kept in
    sync with app/analysis/deployment/adapters.py's _ADAPTERS registry —
    both are keyed by the same language strings."""
    if primary_language == "Python":
        return settings.deployment_validation_python_image
    if primary_language in ("JavaScript", "TypeScript"):
        return settings.deployment_validation_node_image
    if primary_language == "Java":
        return settings.deployment_validation_java_image
    return None


def _build_tar(project_path: Path) -> bytes:
    """Archives project_path as the single top-level entry "workspace"
    (extracted directly at "/" — see __enter__), with every entry's
    ownership forced to the sandbox uid:gid and deterministic mode bits
    — never trusting whatever owner/permission metadata the source
    filesystem happens to report (especially unreliable on a Windows
    dev machine, which has no real POSIX permission bits at all)."""

    def _own_as_sandbox_user(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
        tarinfo.uid = 1000
        tarinfo.gid = 1000
        tarinfo.uname = ""
        tarinfo.gname = ""
        tarinfo.mode = 0o755 if tarinfo.isdir() else 0o644
        return tarinfo

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(project_path, arcname="workspace", filter=_own_as_sandbox_user)
    return buf.getvalue()


class CommandWorkspace:
    """One disposable, isolated container prepared from `project_path`'s
    files, for running a bounded sequence of commands without
    re-provisioning a fresh container per command. Always removed on
    exit, even on error — use as a context manager.

    Never receives AIRS secrets, host bind mounts, or network access to
    any other AIRS service — same network-isolation guarantee as
    SandboxRunner (app/analysis/sandbox/runner.py)."""

    def __init__(self, image: str, project_path: Path):
        self.image = image
        self.project_path = project_path
        self.container = None

    def __enter__(self) -> "CommandWorkspace":
        client = get_docker_client()
        ensure_sandbox_network()
        try:
            self.container = client.containers.run(
                self.image,
                # Keeps the container alive without running anything
                # from the project — commands are injected afterward
                # via exec_run, never via the container's own CMD.
                command=["sleep", str(settings.deployment_validation_workspace_max_wall_clock_seconds)],
                detach=True,
                network=settings.sandbox_network_name,
                mem_limit=f"{settings.sandbox_memory_limit_mb}m",
                memswap_limit=f"{settings.sandbox_memory_limit_mb}m",
                pids_limit=settings.sandbox_pids_limit,
                nano_cpus=settings.sandbox_cpu_nano,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                working_dir=WORKSPACE_DIR,
                # No AIRS env vars/secrets — see module docstring.
                environment={},
            )
        except docker.errors.APIError as exc:
            raise WorkspaceStartError(str(exc)) from exc

        try:
            # Extracted at "/" so the tar's own top-level "workspace"
            # entry creates WORKSPACE_DIR pre-owned by the sandbox user
            # (see _build_tar) — no root exec_run needed at all, so
            # there's nothing here that depends on a capability
            # (CAP_CHOWN) this container doesn't have.
            self.container.put_archive("/", _build_tar(self.project_path))
        except docker.errors.APIError as exc:
            force_remove_container(self.container.id)
            self.container = None
            raise WorkspaceStartError(str(exc)) from exc

        return self

    def run(self, command: list[str], timeout_seconds: float | None = None) -> CommandResult:
        """Runs one bounded command as the non-root sandbox user.
        Enforces a wall-clock timeout by racing exec_run in a background
        thread — docker-py's exec_run has no native per-call timeout —
        and force-removing the whole container (killing the exec with
        it) if the deadline passes."""
        if self.container is None:
            raise RuntimeError("CommandWorkspace used outside its context manager")

        timeout = timeout_seconds or settings.deployment_validation_command_timeout_seconds
        started = time.monotonic()
        result_holder: dict = {}

        def _target():
            try:
                exec_result = self.container.exec_run(
                    command,
                    user=_SANDBOX_UID,
                    workdir=WORKSPACE_DIR,
                    # The base images have no home directory configured
                    # for uid 1000, so pip/npm resolve HOME as empty and
                    # fail trying to write cache/config to "/" itself.
                    # /tmp is world-writable (mode 1777) in every
                    # standard base image regardless of ownership —
                    # simpler and more robust than relying on exactly
                    # what permission bits chown left on WORKSPACE_DIR.
                    environment={"HOME": "/tmp"},
                    demux=True
                )
                result_holder["exit_code"] = exec_result.exit_code
                stdout, stderr = exec_result.output
                result_holder["stdout"] = (stdout or b"").decode(errors="replace")
                result_holder["stderr"] = (stderr or b"").decode(errors="replace")
            except docker.errors.APIError as exc:
                result_holder["error"] = str(exc)

        thread = threading.Thread(target=_target, daemon=True)
        thread.start()
        thread.join(timeout=timeout)
        duration_ms = int((time.monotonic() - started) * 1000)

        if thread.is_alive():
            # Timed out — the whole workspace is compromised for further
            # use (the runaway exec is still attached to it), so the
            # caller's __exit__ will remove it; nothing further is run
            # in this workspace after a timeout.
            return CommandResult(
                command=" ".join(command),
                exit_code=None,
                stdout="",
                stderr="",
                duration_ms=duration_ms,
                timed_out=True,
            )

        if "error" in result_holder:
            return CommandResult(
                command=" ".join(command),
                exit_code=None,
                stdout="",
                stderr=result_holder["error"],
                duration_ms=duration_ms,
                timed_out=False,
            )

        return CommandResult(
            command=" ".join(command),
            exit_code=result_holder["exit_code"],
            stdout=result_holder["stdout"],
            stderr=result_holder["stderr"],
            duration_ms=duration_ms,
            timed_out=False,
        )

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.container is not None:
            force_remove_container(self.container.id)
            self.container = None
