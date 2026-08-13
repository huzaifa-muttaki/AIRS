"""
ResourceSampler — polls the Docker SDK's stats API at a fixed interval,
per BACKEND_ARCHITECTURE.md §10. Uses the SDK's stats endpoint rather
than raw cgroup pseudo-file reads — §10 offers both as an "or", and
direct cgroup access isn't reachable from this Windows dev host (Docker
Desktop's containers run inside a WSL2 VM, invisible to the Windows-side
worker process), so the SDK path is the alternative that's actually
usable here.

Driven externally, one sample at a time (`sample_one`), rather than
looping internally — `runtime_analysis_task` interleaves sampling with
polling the concurrently-running k6 subprocess, so nothing here owns
the wait loop.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

import docker.errors

from app.analysis.sandbox.docker_client import get_docker_client


@dataclass
class ResourceSample:
    time: str
    cpu: float
    memory: float


def _cpu_percent(stats: dict) -> float:
    cpu = stats.get("cpu_stats", {})
    precpu = stats.get("precpu_stats", {})
    cpu_delta = cpu.get("cpu_usage", {}).get("total_usage", 0) - precpu.get("cpu_usage", {}).get("total_usage", 0)
    system_delta = cpu.get("system_cpu_usage", 0) - precpu.get("system_cpu_usage", 0)
    online_cpus = cpu.get("online_cpus") or len(cpu.get("cpu_usage", {}).get("percpu_usage") or [1])
    if system_delta <= 0 or cpu_delta < 0:
        return 0.0
    return round((cpu_delta / system_delta) * online_cpus * 100, 2)


def _memory_percent(stats: dict) -> float:
    mem = stats.get("memory_stats", {})
    usage = mem.get("usage", 0)
    limit = mem.get("limit", 0)
    if limit <= 0:
        return 0.0
    return round((usage / limit) * 100, 2)


class ResourceSampler:
    def sample_one(self, container_id: str) -> ResourceSample | None:
        """One reading, or None if the container is already gone (e.g.
        it crashed mid-test) — the caller decides what that means, this
        just doesn't fabricate a reading for a container that isn't there."""
        client = get_docker_client()
        try:
            container = client.containers.get(container_id)
            stats = container.stats(stream=False)
        except docker.errors.NotFound:
            return None
        return ResourceSample(
            time=datetime.now(timezone.utc).strftime("%H:%M"),
            cpu=_cpu_percent(stats),
            memory=_memory_percent(stats),
        )
