"""
Explicit blocking policy for the Deployment Validation Engine — one
place check executors/the plan generator consult to decide whether a
FAIL on a given check_id blocks deployment readiness, rather than
scattering that judgment across executor code. See
app/analysis/deployment/evaluator.py for how this feeds the verdict.

security.static is deliberately absent from this table — its
blocking-ness depends on the severity of what was actually found
(critical only, per the product decision this phase was approved
under), computed dynamically by its own executor
(app/analysis/deployment/checks/security.py), not looked up here.
"""

BLOCKING_CHECK_IDS = frozenset(
    {
        "structure.entry_point",
        "dependencies.install",
        "build.build",
        "tests.execution",
        "startup.startup",
        "health.health_check",
        "docker.build",
        "docker.container_startup",
    }
)


def is_blocking_check(check_id: str) -> bool:
    return check_id in BLOCKING_CHECK_IDS
