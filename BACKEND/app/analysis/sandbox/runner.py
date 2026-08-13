"""
SandboxRunner — starts the built image as a constrained container and
waits for it to become healthy, applying every constraint in
BACKEND_ARCHITECTURE.md §7's threat table.

On success the container is left RUNNING — ownership of tearing it down
transfers to whichever caller used it (`runtime_analysis_task` for the
happy path, via `app.analysis.sandbox.cleanup.force_remove_container`).
On any failure path here, this module removes the container itself
before returning, so a build/health-check failure never leaves an
orphaned container waiting for the janitor.
"""

import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

import docker.errors

from app.analysis.sandbox.cleanup import force_remove_container
from app.analysis.sandbox.docker_client import ensure_sandbox_network, get_docker_client
from app.core.config import get_settings

settings = get_settings()


@dataclass
class RunResult:
    status: str  # "ok" (left running) | "unhealthy" | "crashed" | "error"
    container_id: str | None = None
    host_port: int | None = None
    exit_code: int | None = None
    logs_tail: str = ""
    reason: str | None = None
    duration_ms: int = 0


class SandboxRunner:
    def start(
        self, image_id: str, container_port: int, on_container_started: Callable[[str], None] | None = None
    ) -> RunResult:
        """`on_container_started` fires the moment the container exists
        (before the health-check wait, which can take up to
        `sandbox_health_check_timeout_seconds`) — the caller uses this to
        persist `ValidationJob.active_container_id` immediately, so
        cancellation can find and force-stop the container even while
        it's still being health-checked, not only after this call
        returns."""
        started = time.monotonic()
        ensure_sandbox_network()
        client = get_docker_client()

        try:
            container = client.containers.run(
                image_id,
                detach=True,
                network=settings.sandbox_network_name,
                ports={f"{container_port}/tcp": ("127.0.0.1", None)},
                mem_limit=f"{settings.sandbox_memory_limit_mb}m",
                memswap_limit=f"{settings.sandbox_memory_limit_mb}m",  # equal to mem_limit disables swap
                pids_limit=settings.sandbox_pids_limit,
                nano_cpus=settings.sandbox_cpu_nano,
                read_only=True,
                tmpfs={"/tmp": ""},
                user="1000:1000",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                # Zero AIRS env vars/secrets — only a safe placeholder the
                # app can read to know what port to bind, per §7's
                # "Secrets leaking into the sandbox" threat row.
                environment={"PORT": str(container_port)},
            )
        except docker.errors.APIError as exc:
            return RunResult(status="error", reason=str(exc), duration_ms=int((time.monotonic() - started) * 1000))

        if on_container_started is not None:
            on_container_started(container.id)

        try:
            host_port = self._resolve_host_port(container, container_port)
            healthy = self._wait_for_health(host_port) if host_port else False
            container.reload()
            duration_ms = int((time.monotonic() - started) * 1000)

            if container.status not in ("running", "created"):
                logs_tail = self._tail_logs(container)
                exit_code = container.attrs.get("State", {}).get("ExitCode")
                force_remove_container(container.id)
                return RunResult(
                    status="crashed",
                    container_id=container.id,
                    host_port=host_port,
                    exit_code=exit_code,
                    logs_tail=logs_tail,
                    duration_ms=duration_ms,
                )

            if not healthy:
                logs_tail = self._tail_logs(container)
                force_remove_container(container.id)
                return RunResult(
                    status="unhealthy",
                    container_id=container.id,
                    host_port=host_port,
                    logs_tail=logs_tail,
                    reason="Container did not become healthy in time.",
                    duration_ms=duration_ms,
                )

            return RunResult(status="ok", container_id=container.id, host_port=host_port, duration_ms=duration_ms)
        except Exception:
            force_remove_container(container.id)
            raise

    def _resolve_host_port(self, container, container_port: int) -> int | None:
        container.reload()
        bindings = (container.attrs.get("NetworkSettings", {}).get("Ports") or {}).get(f"{container_port}/tcp")
        if not bindings:
            return None
        return int(bindings[0]["HostPort"])

    def _wait_for_health(self, host_port: int) -> bool:
        deadline = time.monotonic() + settings.sandbox_health_check_timeout_seconds
        url = f"http://127.0.0.1:{host_port}/"
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(url, timeout=2)
                return True
            except urllib.error.HTTPError:
                return True  # any HTTP response (even 404/500) means the app is up and answering
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(1)
        return False

    def _tail_logs(self, container, lines: int = 50) -> str:
        try:
            return container.logs(tail=lines).decode(errors="replace")
        except docker.errors.APIError:
            return ""
