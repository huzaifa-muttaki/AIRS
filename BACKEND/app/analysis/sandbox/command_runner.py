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
import shlex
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


@dataclass
class ServiceProbeResult:
    """Outcome of starting a component as a long-running service and
    probing it — used by the non-Docker application-startup check."""

    status: str  # "responded" | "no_response" | "exited_early" | "start_error"
    http_status: int | None
    port: int | None
    logs: str
    detail: str
    duration_ms: int


# Common ports a locally-run web app binds when nothing else is
# configured. PORT is injected into the environment too, so a
# PORT-respecting app is covered even if it's not in this list.
_PROBE_PORTS = (8000, 3000, 5000, 8080, 80, 4000, 8888)

_PY_PROBE = (
    "import os,sys,urllib.request,urllib.error\n"
    "ports=[int(os.environ.get('PORT','0'))]+[{ports}]\n"
    "for p in ports:\n"
    "    if not p: continue\n"
    "    try:\n"
    "        r=urllib.request.urlopen('http://127.0.0.1:%d/'%p,timeout=2)\n"
    "        print('OK %d %d'%(p,r.status)); sys.exit(0)\n"
    "    except urllib.error.HTTPError as e:\n"
    "        print('OK %d %d'%(p,e.code)); sys.exit(0)\n"
    "    except Exception:\n"
    "        pass\n"
    "print('NONE'); sys.exit(1)\n"
).format(ports=",".join(str(p) for p in _PROBE_PORTS))

_NODE_PROBE = (
    "const http=require('http');"
    "const ps=[parseInt(process.env.PORT)||0,{ports}].filter(Boolean);"
    "let i=0;"
    "function go(){{if(i>=ps.length){{console.log('NONE');process.exit(1);}}"
    "const p=ps[i++];"
    "const r=http.get({{host:'127.0.0.1',port:p,path:'/',timeout:2000}},res=>{{console.log('OK '+p+' '+res.statusCode);process.exit(0);}});"
    "r.on('error',go);r.on('timeout',()=>{{r.destroy();go();}});}}"
    "go();"
).format(ports=",".join(str(p) for p in _PROBE_PORTS))

# The Java sandbox image (maven:*-eclipse-temurin) has no python or node,
# but its Ubuntu base has bash — probe over bash's /dev/tcp. Any HTTP
# status line back (even 4xx/5xx) means the service is up and answering.
_JAVA_PROBE = (
    'for p in "$SERVER_PORT" "$PORT" {ports}; do '
    '[ -z "$p" ] && continue; '
    'exec 3<>"/dev/tcp/127.0.0.1/$p" 2>/dev/null || continue; '
    'printf "GET / HTTP/1.0\\r\\nHost: 127.0.0.1\\r\\n\\r\\n" >&3; '
    'line=$(head -n1 <&3); exec 3>&- 3<&-; '
    'code=$(printf "%s" "$line" | sed -n "s#^HTTP/[0-9.]* \\([0-9][0-9][0-9]\\).*#\\1#p"); '
    '[ -n "$code" ] && echo "OK $p $code" && exit 0; '
    'done; echo NONE; exit 1'
).format(ports=" ".join(str(p) for p in _PROBE_PORTS))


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


_ARCHIVE_ROOT_NAME = "workspace"


def _looks_like_script(project_path: Path, tar_member_name: str) -> bool:
    """Whether a regular file should be extracted as executable (0o755).

    Deliberately does NOT consult the source filesystem's own executable
    bit — that's exactly what the previous version of this function got
    wrong. This machine is frequently Windows, which has no real POSIX
    executable bit at all, so a project zipped up from a Windows checkout
    (including a committed node_modules/, e.g. npm's own
    node_modules/.bin/vite shim) never carried real "this should be +x"
    information to begin with; trusting os.stat() here would silently
    keep producing the exact same false build failures this was meant to
    fix. A shebang line ("#!...") is the one signal that's both
    OS-independent and ecosystem-agnostic — it identifies npm .bin
    shims, Python console-script shims, shell scripts, etc. equally,
    without guessing from a file extension or path convention, and
    without making arbitrary non-script uploaded files executable."""
    try:
        relative = Path(*Path(tar_member_name).relative_to(_ARCHIVE_ROOT_NAME).parts)
    except ValueError:
        return False
    real_path = project_path / relative
    try:
        with open(real_path, "rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


def _build_tar(project_path: Path) -> bytes:
    """Archives project_path as the single top-level entry "workspace"
    (extracted directly at "/" — see __enter__), with every entry's
    ownership forced to the sandbox uid:gid and deterministic mode bits
    — never trusting whatever owner/permission metadata the source
    filesystem happens to report (especially unreliable on a Windows
    dev machine, which has no real POSIX permission bits at all).
    Regular files get 0o755 instead of 0o644 only when their own content
    starts with a shebang (see _looks_like_script) — everything else
    stays non-executable."""

    def _own_as_sandbox_user(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo:
        tarinfo.uid = 1000
        tarinfo.gid = 1000
        tarinfo.uname = ""
        tarinfo.gname = ""
        if tarinfo.isdir():
            tarinfo.mode = 0o755
        elif tarinfo.isreg() and _looks_like_script(project_path, tarinfo.name):
            tarinfo.mode = 0o755
        else:
            tarinfo.mode = 0o644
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

    def start_service_and_probe(
        self,
        command: list[str],
        *,
        probe_with: str,
        port: int = 8000,
        boot_seconds: float | None = None,
        shell_command: bool = False,
    ) -> ServiceProbeResult:
        """Starts `command` as a long-running service inside this
        workspace (detached, output tee'd to a log), then repeatedly
        probes localhost until it answers HTTP on a common port, exits,
        or the boot window closes. Used by the non-Docker
        application-startup check — a project without a Dockerfile still
        gets a real "does it start and respond" answer instead of a
        blanket NOT_ASSESSED.

        `probe_with` is "python" or "node" — the runtime guaranteed to
        exist in the workspace's base image (the slim images have no
        curl/wget). No process is ever left running: __exit__ removes the
        whole container regardless of outcome."""
        if self.container is None:
            raise RuntimeError("CommandWorkspace used outside its context manager")

        boot = boot_seconds or float(settings.deployment_validation_command_timeout_seconds)
        started = time.monotonic()
        log_path = "/tmp/airs-svc.log"
        exit_path = "/tmp/airs-svc.exit"
        # A Procfile `web:` line is an explicit shell command — run it
        # verbatim so `$PORT` / `$VAR` expand (Heroku/Render/Railway all
        # do this). An argv list from an adapter/entry point is quoted
        # per-token so nothing is re-interpreted.
        shell_cmd = " ".join(command) if shell_command else " ".join(shlex.quote(part) for part in command)
        launch = f"({shell_cmd}) > {log_path} 2>&1; echo $? > {exit_path}"

        try:
            self.container.exec_run(
                # `bash` (not `sh`) so the Java /dev/tcp probe and any
                # bash-only start script behave; every base image AIRS
                # uses has bash.
                ["bash", "-c", launch],
                user=_SANDBOX_UID,
                workdir=WORKSPACE_DIR,
                # SERVER_PORT is Spring Boot's relaxed-binding env for
                # server.port — harmless for non-Java runtimes.
                environment={"HOME": "/tmp", "PORT": str(port), "SERVER_PORT": str(port), "HOST": "0.0.0.0"},
                detach=True,
            )
        except docker.errors.APIError as exc:
            return ServiceProbeResult(
                status="start_error",
                http_status=None,
                port=None,
                logs="",
                detail=f"Could not launch the start command: {exc}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        if probe_with == "python":
            probe_cmd = ["python", "-c", _PY_PROBE]
        elif probe_with == "java":
            probe_cmd = ["bash", "-c", _JAVA_PROBE]
        else:
            probe_cmd = ["node", "-e", _NODE_PROBE]

        deadline = time.monotonic() + boot
        while time.monotonic() < deadline:
            time.sleep(2.0)
            # Did the start process already exit? A service shouldn't. The
            # `test -f ... && cat` form yields the exit code only once the
            # file actually exists, never a "no such file" error string.
            exited = self._quiet_exec(["sh", "-c", f"test -f {exit_path} && cat {exit_path} || true"])
            if exited is not None and exited.strip():
                logs = (self._quiet_exec(["sh", "-c", f"cat {log_path} 2>/dev/null || true"]) or "")[-4000:]
                return ServiceProbeResult(
                    status="exited_early",
                    http_status=None,
                    port=None,
                    logs=logs,
                    detail=f"The start command exited (code {exited.strip()}) instead of staying up as a service.",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            probe = self._quiet_exec(
                probe_cmd, environment={"HOME": "/tmp", "PORT": str(port), "SERVER_PORT": str(port)}
            )
            if probe and probe.startswith("OK "):
                _, hit_port, http_status = probe.split()
                return ServiceProbeResult(
                    status="responded",
                    http_status=int(http_status),
                    port=int(hit_port),
                    logs=(self._quiet_exec(["sh", "-c", f"cat {log_path} 2>/dev/null || true"]) or "")[-4000:],
                    detail=f"Application responded with HTTP {http_status} on port {hit_port}.",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )

        logs = (self._quiet_exec(["sh", "-c", f"cat {log_path} 2>/dev/null || true"]) or "")[-4000:]
        return ServiceProbeResult(
            status="no_response",
            http_status=None,
            port=None,
            logs=logs,
            detail=(
                f"The start command kept running but did not answer HTTP on a common port "
                f"(tried {', '.join(str(p) for p in _PROBE_PORTS)}) within {int(boot)}s. It may bind a "
                f"non-standard port or need configuration AIRS wasn't given."
            ),
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def _quiet_exec(self, command: list[str], environment: dict | None = None) -> str | None:
        """A short, best-effort exec used for probing/log-reading during
        start_service_and_probe — returns combined output, or None on any
        Docker error (treated as "couldn't tell", never fatal)."""
        try:
            result = self.container.exec_run(
                command,
                user=_SANDBOX_UID,
                workdir=WORKSPACE_DIR,
                environment=environment or {"HOME": "/tmp"},
            )
            return (result.output or b"").decode(errors="replace")
        except docker.errors.APIError:
            return None

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.container is not None:
            force_remove_container(self.container.id)
            self.container = None
