"""
Container force-removal — the single implementation used by (a) a
failed/finished sandbox run's own teardown (runner.py), (b) cancellation
(`force_stop_container_task`, app/worker/tasks.py), and (c) the janitor
sweep (`janitor_sweep_task`). One implementation, three callers, per
BACKEND_ARCHITECTURE.md §7's "finally: force-remove the container...
unconditionally" requirement.
"""

import docker.errors

from app.analysis.sandbox.docker_client import get_docker_client


def force_remove_container(container_id: str) -> None:
    """Best-effort — a container that's already gone is not an error."""
    client = get_docker_client()
    try:
        container = client.containers.get(container_id)
    except docker.errors.NotFound:
        return

    try:
        container.stop(timeout=10)
    except docker.errors.APIError:
        pass

    try:
        container.remove(force=True)
    except docker.errors.NotFound:
        pass
