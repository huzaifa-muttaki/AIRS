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
    },
    beat_schedule={
        "sandbox-janitor-sweep": {
            "task": "app.worker.tasks.janitor_sweep_task",
            "schedule": settings.janitor_interval_minutes * 60,
        },
    },
)
