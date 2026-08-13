"""
Docker image builder — BACKEND_ARCHITECTURE.md §7's build step.

Runs under the same resource constraints as the run step (§7: "there is
no trusted build, sandboxed run split"), with one deliberate,
flagged-for-approval difference from a literal reading of §7: outbound
network is allowed during build only. `pip install`/`npm install`
genuinely need it, and the product's own advertised stack (Python/
FastAPI, per SUPPORTED_TECH in the frontend) would be unbuildable
without it. No AIRS secrets and no inbound ports are ever exposed to
the build — it never joins the isolated run-time network from
docker_client.py.

MVP scope: single-container Dockerfile builds only. A project shipping
only a docker-compose.yml is detected and reported as unsupported, not
attempted — full compose orchestration (multiple services, networks,
volumes) is real added complexity deferred, not built speculatively.
"""

import time
from dataclasses import dataclass
from pathlib import Path

import docker.errors

from app.analysis.sandbox.docker_client import get_docker_client
from app.core.config import get_settings

settings = get_settings()


@dataclass
class BuildResult:
    status: str  # "ok" | "skipped" | "error"
    image_id: str | None = None
    exposed_port: int | None = None
    log_tail: str = ""
    reason: str | None = None
    duration_ms: int = 0


def build_image(project_path: Path) -> BuildResult:
    started = time.monotonic()
    dockerfile = project_path / "Dockerfile"
    if not dockerfile.is_file():
        has_compose = (project_path / "docker-compose.yml").is_file() or (
            project_path / "docker-compose.yaml"
        ).is_file()
        reason = (
            "docker-compose orchestration is not supported yet — single-container Dockerfile builds only."
            if has_compose
            else "No Dockerfile found at the project root."
        )
        return BuildResult(status="skipped", reason=reason, duration_ms=int((time.monotonic() - started) * 1000))

    client = get_docker_client()
    try:
        image, _build_logs = client.images.build(
            path=str(project_path),
            rm=True,
            forcerm=True,
            timeout=settings.sandbox_build_timeout_seconds,
            # Deliberately the default bridge network (outbound-only),
            # not the isolated sandbox_network_name — see module docstring.
            network_mode="bridge",
        )
    except docker.errors.BuildError as exc:
        log_tail = "\n".join(str(chunk) for chunk in list(exc.build_log)[-20:])
        return BuildResult(
            status="error", reason=str(exc), log_tail=log_tail, duration_ms=int((time.monotonic() - started) * 1000)
        )
    except docker.errors.APIError as exc:
        return BuildResult(status="error", reason=str(exc), duration_ms=int((time.monotonic() - started) * 1000))

    exposed = list((image.attrs.get("Config") or {}).get("ExposedPorts", {}).keys())
    duration_ms = int((time.monotonic() - started) * 1000)

    if len(exposed) != 1:
        return BuildResult(
            status="skipped",
            image_id=image.id,
            reason=f"Could not determine a single exposed port (found {len(exposed)}: {exposed}).",
            duration_ms=duration_ms,
        )

    port = int(exposed[0].split("/")[0])
    return BuildResult(status="ok", image_id=image.id, exposed_port=port, duration_ms=duration_ms)
