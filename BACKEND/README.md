# AIRS Backend — Local Development

This started as the Phase 2 backend foundation for AIRS and now includes
Phases 4-8 (validation pipeline, static analysis + dependency scanning,
sandbox execution + runtime monitoring, signal aggregation + deployment
assessment, AI explanation). See `BACKEND/ARCHITECTURE.md` for what's
actually implemented vs. deliberately not yet, and
`/BACKEND_ARCHITECTURE.md` (repo root) for the full system design this
implements a slice of.

## Verification status (last run 2026-08-11, against real infrastructure)

Docker Desktop + WSL2 are now installed. **Everything below that was
previously BLOCKED for lack of Postgres/Redis has been re-verified
against the real, running containers from `docker-compose.dev.yml`** —
not SQLite, not mocked. SQLite is still used for the automated test
suite only (`pytest`, unchanged, still infra-free by design), never as
an application-level substitute for Postgres.

| Check | Result | Evidence |
|---|---|---|
| Backend package imports | **PASS** | `python -c "import app.models, app.main"` clean |
| FastAPI app imports, all routes register | **PASS** | 15 documented paths + `/health` present in `/openapi.json` |
| `uvicorn` actually starts and serves | **PASS** | Real HTTP 200s from `/health`, `/docs`, `/openapi.json` |
| SQLAlchemy models import, all 10 tables register | **PASS** | `Base.metadata.tables` lists all 10 |
| Pydantic schemas import and serialize (camelCase) | **PASS** | Verified field-for-field against `src/types/*.ts` |
| `docker compose -f docker-compose.dev.yml up -d` | **PASS** | Both `backend-postgres-1` and `backend-redis-1` reached `(healthy)` in `docker compose ps` |
| Postgres/Redis reachable from the host (not just Docker's internal healthcheck) | **PASS** | `pg_isready`, `redis-cli ping` → `PONG`, and a real `redis.from_url(...).ping()` from Python all succeeded |
| Alembic migration against **real PostgreSQL** | **PASS** | `Context impl PostgresqlImpl` in the migration log (not `SQLiteImpl`); independently confirmed via `docker exec ... psql -c "\dt"` — all 10 tables + `alembic_version` |
| Postgres-native ENUM types + foreign keys | **PASS** | `\dT` shows all 11 enum types created; `\d validation_jobs` confirms FKs enforced exactly as designed, including that `report_id` correctly has *no* FK (the deliberate circular-FK-avoidance choice) |
| Real `POST /auth/register` → **PostgreSQL** | **PASS** | Returned a real UUID; row independently confirmed via `psql`: `SELECT * FROM users` |
| Password hashing in the real database | **PASS** | `$2b$12$...`, 60 chars — bcrypt, not plaintext |
| Real `POST /auth/login` → `GET /auth/me` | **PASS** | Real JWT issued and accepted; `GET /auth/me` with no token independently confirmed still 401 |
| Redis connectivity | **PASS** | (previously BLOCKED — see prior run below) |
| Celery worker → real Redis broker | **PASS** | Worker log: `Connected to redis://localhost:6379/0` then `ready.` (previously blocked at exactly this line) |
| Celery task round trip (client → Redis → worker → Redis → client) | **PASS** | Dispatched `health_check_task` from a separate process; same task ID appears in both the client's result and the worker's own `received`/`succeeded` log lines — independent corroboration, not just trusting `.get()` |
| Full test suite | **PASS** | 38/38, `pytest -v` (unchanged, still SQLite-backed by design) |
| Frontend still builds | **PASS** | `npm run build` clean, identical output, 0 files under `src/` touched |
| No real secrets in the repo | **PASS** | `BACKEND/.env` created locally for this verification, confirmed gitignored (`git check-ignore` matches it), never printed to logs/chat, never committed |

<details>
<summary>Prior run (2026-08-09), before Docker/Postgres/Redis were installed — kept for history</summary>

At that time, everything above requiring real Postgres/Redis was
explicitly BLOCKED (not silently substituted): the app's own attempt to
reach Postgres failed with `psycopg.OperationalError: connection to
server at "127.0.0.1", port 5432 failed`, Redis connectivity failed with
`ConnectionError: ... target machine actively refused it`, and the
Celery worker booted correctly but hung waiting for the broker. That
BLOCKED evidence is what made today's PASS results meaningful — the app
was always correctly configured for Postgres/Redis, it just had nothing
to talk to yet.

</details>

## 1. Create the Python environment

Requires Python 3.12+ (the official python.org build — not an MSYS2/MinGW
Python; its non-standard ABI has no matching PyPI wheels for `pydantic-core`
and will force a from-source build that fails without a Rust toolchain).

```bash
cd BACKEND
python -m venv .venv
```

Activate it:

- Windows (PowerShell): `.venv\Scripts\Activate.ps1`
- Windows (cmd): `.venv\Scripts\activate.bat`
- macOS/Linux: `source .venv/bin/activate`

## 2. Install dependencies

```bash
pip install -r requirements.txt
```

## 3. Configure `.env`

```bash
cp .env.example .env
```

Edit `.env` — at minimum change `JWT_SECRET_KEY` to a real secret for
anything beyond local testing:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Never commit `.env`.

## 4. Start PostgreSQL and Redis

A minimal dev-only Docker Compose file is provided (this is **not** the
sandbox execution environment — see `BACKEND/ARCHITECTURE.md` §Sandbox):

```bash
docker compose -f docker-compose.dev.yml up -d
```

No Docker? Point `DATABASE_URL`/`REDIS_URL` in `.env` at any Postgres 16+
and Redis 7+ instance you have locally or in the cloud (e.g. a free
Supabase/Neon Postgres and a free Upstash Redis both work fine for local
dev).

## 5. Run migrations

```bash
alembic upgrade head
```

This creates all 10 Phase 2 tables. To generate a new migration after
changing a model:

```bash
alembic revision --autogenerate -m "describe the change"
alembic upgrade head
```

## 6-7. Start the API and the Celery worker

**Windows: one command does steps 4, 6, and 7 together** —
`start-dev.ps1` starts Postgres/Redis, then opens the API and the
Celery worker each in their own window, with the worker already
subscribed to the correct queues (see the note below on why that
matters):

```powershell
.\start-dev.ps1
```

> **This has already caused a real outage once.** A worker was
> started by hand in a spare terminal with only `--pool=solo`
> remembered and `-Q celery,sandbox` forgotten — it ran, looked
> completely healthy (`celery inspect ping` succeeds fine with a
> queue-less worker), and every real validation job silently stalled
> at Sandbox Execution. Prefer `start-dev.ps1` on Windows — it verifies
> the worker's own startup banner lists both queues before reporting
> success. If you do start a worker by hand, copy the full command
> below rather than retyping it from memory.

Manual/cross-platform equivalent, in two separate terminals (same venv
activated in each):

```bash
# Terminal 1 — the API
uvicorn app.main:app --reload --port 8000
```

```bash
# Terminal 2 — the Celery worker. Sandbox/runtime tasks route to their
# own `sandbox` queue (BACKEND_ARCHITECTURE.md §7 — bounded concurrency,
# separate from lightweight stages) — a worker started WITHOUT `-Q
# celery,sandbox` will silently never consume them: static analysis and
# dependency validation will complete normally, then the job will stall
# forever at Sandbox Execution with no error anywhere, because nothing
# is wrong except that nothing is listening on that queue. Always
# include both queues, even for local dev with a single worker.
#
# --pool=solo, not the default `prefork`: prefork depends on POSIX
# fork(), which native Windows Python doesn't have. On Windows, a
# prefork worker connects fine and even drains a few queued tasks, then
# silently stalls partway through a real backlog with no error logged —
# confirmed by direct reproduction. `solo` is Celery's own documented
# recommendation for Windows. On macOS/Linux, `--concurrency=2` with the
# default pool works and gives real parallelism if you'd rather use it —
# `solo` is required on Windows specifically, not everywhere.
celery -A app.worker.celery_app worker -Q celery,sandbox --pool=solo --loglevel=info
```

- API root: http://localhost:8000
- Interactive docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health

To confirm the whole chain works with Redis actually running:

```python
from app.worker.tasks import health_check_task
result = health_check_task.delay()
print(result.get(timeout=5))
# {'status': 'ok', 'checked_at': '...'}
```

## 7b. Start Celery Beat (Phase 6 — the sandbox janitor)

In a third terminal (same venv activated):

```bash
celery -A app.worker.celery_app beat --loglevel=info
```

Drives `janitor_sweep_task` on a schedule (`janitor_interval_minutes`,
default 5) — force-removes any sandbox container older than
`janitor_max_container_age_minutes` (default 15), independent of
whether the pipeline task that created it is still alive. Optional for
local dev if you're not planning to leave sandbox jobs running
unattended, but not optional for anything resembling production.

### Prerequisites for Phase 6 (Sandbox Execution + Runtime Monitoring)

- **Docker Desktop**, already required since the infra phase — sandbox
  containers use the same daemon as `docker-compose.dev.yml`, just a
  separate isolated network (`airs-sandbox-internal`, created
  automatically on first use).
- **k6**, for the load-test step (`RUNTIME_ANALYSIS`) — a standalone
  binary, not pip-installable: https://k6.io/docs/get-started/installation/.
  Without it, `runtime_analysis_task` completes honestly with a
  "k6 not installed" detail rather than failing the job or fabricating
  numbers — resource sampling is skipped too in that case, since there's
  no load to sample resource usage under.

### Prerequisites for Phase 8 (AI Explanation)

- **`ANTHROPIC_API_KEY`** — set it in `.env` to get real AI explanations.
  Without it, `AI_EXPLANATION` still completes (it never fails the job)
  with a deterministic fallback string and an `AIExplanation` row
  recording `status=error` — see `BACKEND/ARCHITECTURE.md` for the full
  failure-handling design. No other setup is required; `anthropic` is a
  normal `requirements.txt` dependency.

## 8. Run tests

```bash
pytest -v
```

Tests run against an in-memory SQLite database, not PostgreSQL — this
development environment had no local Postgres/Redis available while
building Phase 2, so the test suite is deliberately infrastructure-free
(no Docker, no network) so it runs anywhere. Before trusting this in a
real deployment, also run `alembic upgrade head` against a real
PostgreSQL instance (step 5) and confirm the API works end to end
against it manually via `/docs`.

Coverage report:

```bash
pytest --cov=app --cov-report=term-missing
```

## What's NOT implemented yet (by design)

- Per-attempt `AIExplanation` metadata (model, prompt version, latency,
  every retry) isn't exposed via any endpoint — only the flattened
  latest explanation text is (`ValidationReportOut.aiExplanation`),
  matching what the frontend consumes today.
- Static analysis is Python-only (Pylint/Bandit/Radon); dependency
  scanning parses `requirements.txt` exact pins only, against OSV.dev.
- Sandbox execution supports single-container Dockerfile builds only —
  a project shipping only a `docker-compose.yml` is detected and
  reported as unsupported, not attempted. See `app/analysis/sandbox/`.
- Runtime monitoring's load-test script hits `/` only — no OpenAPI-based
  route auto-discovery.
- Real object storage (S3/MinIO) — uploads are written to
  `BACKEND/storage/` on local disk behind an interface designed to be
  swapped for S3 later (`app/services/storage.py`).
- GitHub repository cloning — a GitHub-sourced project records the repo
  URL only; nothing fetches its contents, so its `sandbox_execution`/
  `runtime_analysis` stages (like `static_analysis`/`dependency_validation`)
  complete with an honest "nothing to scan" detail.
- Sandbox isolation is plain Docker (§7's accepted MVP residual risk,
  Open Question 3) — not gVisor/Firecracker/a managed provider.
