"""
Central application configuration, read once from environment variables /
a local .env file. Nothing else in the app should call `os.environ` or
read `.env` directly — this is the single seam, matching the pattern the
frontend already uses in its own `src/config/env.ts`.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    debug: bool = True

    # Database
    database_url: str = "postgresql+psycopg://airs:airs@localhost:5432/airs"

    # Redis (Celery broker/result backend + token blocklist)
    redis_url: str = "redis://localhost:6379/0"

    # Auth / JWT
    jwt_secret_key: str = "changeme-do-not-use-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # Google Sign-In. Public by design (a Google OAuth Client ID is meant
    # to be embedded in frontend code, not secret) — verifying an ID token
    # server-side needs only this, never a client secret. None by default:
    # missing config is a real, explicitly-handled failure mode (POST
    # /auth/google refuses to run), not something a fake default should hide.
    google_client_id: str | None = None

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Object storage (S3-compatible; not yet wired to a real client — see ARCHITECTURE.md)
    storage_endpoint: str = "http://localhost:9000"
    storage_access_key: str = "minioadmin"
    storage_secret_key: str = "minioadmin"
    storage_bucket: str = "airs-uploads"

    # Validation pipeline (Phase 4 skeleton — see app/worker/tasks.py).
    # The only reason this exists is so the still-stubbed stages take
    # *some* visible time, letting the frontend's polling and this
    # phase's own tests observe real in_progress -> completed transitions
    # instead of a chain that finishes inside one HTTP response.
    pipeline_stub_stage_delay_seconds: float = 1.0

    # --- Pipeline reliability (stall detection + per-stage time limits) ---
    # A running job that hasn't advanced a stage in this long is treated
    # as stalled (worker died / was restarted mid-run) and force-failed
    # with an explanatory error, so the frontend never polls forever
    # behind a frozen progress bar. Chosen well above the longest a
    # single legitimate stage can take (sandbox build ~300s + run ~30s,
    # deployment validation installs/builds are a *separate* task) so a
    # slow-but-healthy run is never killed.
    job_stale_after_seconds: int = 1800  # 30 min
    # Celery per-task limits. `soft` raises SoftTimeLimitExceeded (caught,
    # turns into a clean stage failure); `hard` SIGKILLs the worker child
    # as a last resort. "heavy" covers the sandbox/runtime stages that
    # legitimately shell out to docker build + a load test; "light"
    # covers the pure-CPU / single-HTTP-call stages.
    pipeline_light_stage_soft_timeout_seconds: int = 240
    pipeline_light_stage_hard_timeout_seconds: int = 300
    pipeline_heavy_stage_soft_timeout_seconds: int = 780
    pipeline_heavy_stage_hard_timeout_seconds: int = 900

    # Analysis tools (Phase 5 — app/analysis/*). Subprocess/HTTP timeouts
    # and archive-extraction limits; nothing here existed before this
    # phase since no stage did real I/O until now.
    analysis_subprocess_timeout_seconds: float = 60.0
    osv_request_timeout_seconds: float = 15.0
    osv_retry_backoff_seconds: float = 1.0
    max_archive_entries: int = 10_000
    max_archive_extracted_bytes: int = 500 * 1024 * 1024  # matches MAX_UPLOAD_BYTES in app/api/projects.py

    # Sandbox Execution + Runtime Monitoring (Phase 6 — app/analysis/sandbox,
    # app/analysis/runtime). See BACKEND_ARCHITECTURE.md §7/§10 for the
    # threat model these numbers implement.
    sandbox_max_wall_clock_seconds: int = 600
    sandbox_build_timeout_seconds: int = 300
    sandbox_memory_limit_mb: int = 768
    sandbox_pids_limit: int = 256
    sandbox_cpu_nano: int = 1_000_000_000  # 1 vCPU, docker-py's nano_cpus unit
    sandbox_health_check_timeout_seconds: int = 30
    sandbox_network_name: str = "airs-sandbox-internal"
    sandbox_max_concurrent_containers: int = 2
    janitor_max_container_age_minutes: int = 15
    janitor_interval_minutes: int = 5

    runtime_load_test_duration_seconds: int = 30
    runtime_load_test_vus: int = 5
    runtime_sampler_interval_seconds: float = 2.0
    k6_binary_path: str = "k6"

    # Deployment Validation Engine (Phase 2 — app/analysis/deployment,
    # app/analysis/sandbox/command_runner.py). Reuses sandbox_memory_limit_mb/
    # sandbox_pids_limit/sandbox_cpu_nano/sandbox_network_name as-is
    # rather than duplicating them — same isolation, different use case
    # (bounded one-off commands, not a long-lived service). Base images
    # are deliberately configurable, never hardcoded inline, so they can
    # be changed without a code change.
    deployment_validation_python_image: str = "python:3.12-slim"
    deployment_validation_node_image: str = "node:20-slim"
    # Includes both a JDK and Maven; Gradle projects use their own
    # committed wrapper (./gradlew) instead of a separately installed
    # Gradle — see app/analysis/deployment/adapters.py::JavaAdapter.
    deployment_validation_java_image: str = "maven:3.9-eclipse-temurin-21"
    deployment_validation_command_timeout_seconds: int = 120
    # Build/test tooling for Java (and larger JS builds) genuinely needs
    # more headroom than a pip/npm install — separate, longer budget
    # rather than stretching the general command timeout for everyone.
    deployment_validation_build_timeout_seconds: int = 300
    # How long the non-Docker application-startup check waits for a
    # started service to answer HTTP before reporting "kept running but
    # didn't respond". Enough for a Python import + bind, or `npm start`
    # after a completed install.
    deployment_validation_startup_probe_seconds: int = 45
    deployment_validation_workspace_max_wall_clock_seconds: int = 500
    deployment_validation_engine_version: str = "v2"

    # Signal Aggregation (Phase 7 — app/analysis/signals). Path is
    # relative to the process's cwd (BACKEND/, how uvicorn/celery are
    # always started here), matching every other relative path in this
    # config (e.g. app/services/storage.py's STORAGE_ROOT).
    scoring_profile_path: str = "app/analysis/signals/scoring_profile_v2.yaml"

    # AI Explanation (Phase 8 — app/analysis/ai). BACKEND_ARCHITECTURE.md
    # §13: the AI_EXPLANATION stage has its own timeout, independent of
    # the rest of the pipeline. `anthropic_api_key` is intentionally
    # None by default (never a real-looking placeholder) — missing-key
    # is a real, explicitly-handled failure mode, not something a fake
    # default should paper over.
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5"
    ai_explanation_timeout_seconds: float = 30.0
    ai_explanation_max_tokens: int = 1024
    ai_explanation_max_findings: int = 30
    ai_prompt_template_version: str = "v1"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
