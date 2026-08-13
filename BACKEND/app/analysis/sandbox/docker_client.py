"""
Thin Docker SDK wrapper — the one place that touches `docker.from_env()`
and the isolated sandbox network, per BACKEND_ARCHITECTURE.md §7.

IMPORTANT, discovered during this phase's own manual verification (not
in the original plan — see BACKEND/ARCHITECTURE.md's Phase 6 section for
the full writeup): the original design used a Docker network created
with `internal: true`, on the assumption that it would block a
container's route to the internet while still letting the worker reach
its published port via a loopback host binding. Real testing proved
that assumption wrong — Docker's `internal: true` blocks ALL traffic
that isn't between containers on that same network, **including from
the Docker host itself**, so a container's published port never
actually becomes reachable (`NetworkSettings.Ports` came back with an
empty binding list, confirmed by direct reproduction with docker-py).

**Current state**: a plain (non-internal) custom bridge network. This
correctly restores port publishing (verified), and still gives real
network **segmentation** from AIRS's own infrastructure — the sandbox
network is entirely separate from docker-compose's network, so a
sandboxed container has no path to Postgres/Redis or any other AIRS
service. **It does NOT block the container's outbound internet access**
— §7's "Outbound network abuse" mitigation is consequently NOT fully
implemented by this phase; flagged here and in the security section of
BACKEND/ARCHITECTURE.md rather than silently claimed. The two real
options to close this gap (host-level firewall rules scoped to the
sandbox network, or running the load-test harness itself as a container
on an `internal: true` network so it reaches the target purely via
container-to-container DNS with no port publishing needed at all) are
both real, implementable follow-ups — neither is built in this phase.
"""

import docker
from docker.errors import NotFound

from app.core.config import get_settings

settings = get_settings()

_client: docker.DockerClient | None = None


def get_docker_client() -> docker.DockerClient:
    global _client
    if _client is None:
        _client = docker.from_env()
    return _client


def ensure_sandbox_network() -> None:
    """Idempotent — safe to call before every sandbox run."""
    client = get_docker_client()
    try:
        client.networks.get(settings.sandbox_network_name)
    except NotFound:
        client.networks.create(settings.sandbox_network_name, driver="bridge")
