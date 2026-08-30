"""
Celery application wiring — the "FastAPI -> Redis -> Celery Worker"
half of Phase 2's goal, since extended by every phase that added real
tasks (see app/worker/tasks.py's docstring for what's real so far).

Start a worker consuming both the default queue and the bounded
sandbox queue (BACKEND_ARCHITECTURE.md §7: "Celery worker concurrency
for the sandbox_execution queue is explicitly bounded, separate from
other queues"):
    celery -A app.worker.celery_app worker -Q celery,sandbox --concurrency=2

Start the beat scheduler (Phase 6 — drives the sandbox janitor sweep,
§7's "safety net under the normal cleanup path"), as a separate process:
    celery -A app.worker.celery_app beat --loglevel=info
"""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "airs",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_routes={
        "app.worker.tasks.sandbox_execution_task": {"queue": "sandbox"},
        "app.worker.tasks.runtime_analysis_task": {"queue": "sandbox"},
        # Multi-language static analysis provisions a sandbox container
        # (npm install + ESLint/tsc) for JS/TS projects — same bounded
        # queue as the other container-provisioning stages.
        "app.worker.tasks.static_analysis_task": {"queue": "sandbox"},
        # M5: dependency validation spins a Maven/Gradle sandbox for Java
        # projects (M2 resolve_java), and the Deployment Validation Engine
        # runs real dependency-install / build / startup / test containers.
        # Both belong on the bounded sandbox queue so container concurrency
        # stays capped, not on the lightweight default queue.
        "app.worker.tasks.dependency_validation_task": {"queue": "sandbox"},
        "app.worker.tasks.run_deployment_validation_task": {"queue": "sandbox"},
    },
    beat_schedule={
        "sandbox-janitor-sweep": {
            "task": "app.worker.tasks.janitor_sweep_task",
            "schedule": settings.janitor_interval_minutes * 60,
        },
        # Stall watchdog — force-fails jobs whose worker died mid-run so
        # they never sit RUNNING forever (BACKEND/ARCHITECTURE.md's
        # reliability gap). Runs every minute; the actual stale threshold
        # is settings.job_stale_after_seconds.
        "reconcile-stale-jobs": {
            "task": "app.worker.tasks.reconcile_stale_jobs_task",
            "schedule": 60.0,
        },
    },
)
