# AIRS Backend Architecture Specification

**Status:** Architecture phase only. No backend code, dependencies, migrations, containers, or frontend changes were made while producing this document.

**Scope of this document:** design the backend that will eventually replace the frontend's mock services (`src/services/mock/*`) without requiring a frontend rewrite. The frontend (React + TanStack Query + a typed service layer) is treated as an already-fixed contract — this document designs the backend *to* that contract, not the other way around.

---

## 0. What the frontend already commits us to

Before designing anything new, here is what inspection of `d:/AIRS/src` established as ground truth. Every section below is written to be consistent with this, not aspirational.

- **Domain split already assumed by the frontend:** `Project` (metadata) ≠ `ValidationJob` (one pipeline run) ≠ `ValidationReport` (the output of a completed run). See `src/types/project.ts`, `src/types/validation.ts`, `src/types/report.ts`. The backend must preserve this three-way split.
- **Pipeline stages are a closed union today:** `src/types/validation.ts` defines `PipelineStage = "uploaded" | "queued" | "static_analysis" | "dependency_validation" | "sandbox_execution" | "runtime_analysis" | "scoring" | "completed" | "report_generated"`, and `src/config/pipeline.ts` is its single source of truth for display copy. This phase's brief specifies a *more granular* lifecycle (separate `SIGNAL_AGGREGATION`, `DEPLOYMENT_ASSESSMENT`, `AI_EXPLANATION` stages). This is a real mismatch — see §5 and Open Question 1.
- **`EngineeringSignals` is a fixed, always-fully-populated object** with 11 numeric/enum fields (`src/types/report.ts`) — not a variable list. The API must always return all 11, never a subset.
- **The frontend already has the seam built for this swap.** `src/services/api/client.ts` is a working `fetch` wrapper that is *not yet called by anything* — every `*.service.ts` currently delegates to `services/mock/*`. The documented intent (in the code's own comments) is: swap a mock call for an `apiClient.get/post(...)` call, one service at a time, with zero changes to hooks, pages, or components. This document's job is to make sure the backend's response shapes make that swap trivial.
- **The frontend polls, it doesn't subscribe.** `useValidationJob` (`src/hooks/queries/useValidationJob.ts`) uses TanStack Query's `refetchInterval`, self-cancelling once `isJobTerminal()` is true. This is a deliberate, already-working mechanism — the backend does not need to support WebSockets/SSE for the MVP to function.
- **`useDashboardSummary` already composes multiple calls into one shape client-side**, with a code comment stating the real backend will likely want to do this composition server-side instead. §7/§9 take that suggestion.

---

## 1. Architecture Overview

```
┌──────────────────────────┐
│      Frontend (React)     │
│  src/services/*.service   │  ← already exists, already typed
│  src/hooks/queries/*      │
└─────────────┬──────────────┘
              │ HTTPS / JSON  (fetch, via services/api/client.ts)
              ▼
┌───────────────────────────────────────────────────┐
│                     API Layer                        │
│              FastAPI — modular monolith               │
│                                                         │
│   /auth        /projects       /validation   /reports  │
│   /dashboard                                            │
│                                                         │
│   Each router calls into an in-process "service module" │
│   (Auth, Project, ValidationJob, Report) — plain Python  │
│   modules/classes, not network calls.                   │
└───────┬────────────────────────────────────┬───────────┘
        │ reads/writes (SQLAlchemy)          │ enqueues job
        ▼                                     ▼
┌───────────────────┐              ┌─────────────────────┐
│   PostgreSQL        │              │  Redis (broker +     │
│   system of record  │◄────────────┤  Celery result       │
│                      │  workers    │  backend + cache)    │
└──────────┬───────────┘  write       └──────────┬───────────┘
           │ back                                 │ dispatches task
           │                                       ▼
           │                        ┌─────────────────────────────────┐
           │                        │      Celery Worker Pool           │
           │                        │      = "Analysis Engine"          │
           │                        │                                    │
           │                        │  1. Static Analysis  (in-process   │
           │                        │     subprocess tool adapters)      │
           │                        │  2. Dependency Validation (calls   │
           │                        │     OSV.dev / npm audit / etc.)    │
           │                        │  3. Sandbox Execution ─────────────┼──► Docker Engine
           │                        │     (spawns isolated container)    │    (isolated, network=off,
           │                        │  4. Runtime Monitoring (load-test  │     cpu/mem/pids capped)
           │                        │     + resource sampling of #3)     │
           │                        │  5. Signal Aggregation (pure       │
           │                        │     Python, deterministic)         │
           │                        │  6. AI Explanation ─────────────────┼──► Anthropic API
           │                        │  7. Report assembly                │    (explanation only,
           │                        └──────────────┬──────────────────────┘    never scores)
           │                                        │ writes results
           └────────────────────────────────────────┘
                                                     │
                                                     ▼
                                        ┌─────────────────────┐
                                        │  Object Storage        │
                                        │  (S3-compatible:        │
                                        │   MinIO dev / S3 or R2  │
                                        │   prod)                 │
                                        │  — uploaded archives,   │
                                        │    sandbox logs/artifacts│
                                        └─────────────────────┘
```

**Communication summary**

| From | To | Mechanism |
|---|---|---|
| Frontend | API Layer | HTTPS/JSON, short-lived request/response |
| API Layer | PostgreSQL | SQLAlchemy, synchronous within the request for reads/simple writes |
| API Layer | Redis/Celery | Enqueue a task (`validation.run_pipeline.delay(job_id)`) then return `202 Accepted` immediately — the API never blocks on a validation job |
| Celery Worker | PostgreSQL | Writes stage transitions, findings, signals, report — same DB, same ORM models |
| Celery Worker | Docker Engine | Docker SDK for Python, to create/run/kill/remove sandbox containers |
| Celery Worker | Object Storage | S3 API (`boto3`/`aioboto3`) for reading uploaded archives and writing sandbox artifacts |
| Celery Worker | Anthropic API | One bounded call per job, at the `AI_EXPLANATION` stage only |
| Frontend | ValidationJob progress | **Polling** — `GET /validation/{job_id}` every 2s, matching the frontend's existing `refetchInterval` behavior. No new transport needed for MVP. |

The API layer and the worker pool are **one codebase, two entry points** (`uvicorn app.main:app` vs `celery -A app.worker worker`) — this is the "modular monolith" from §3, not two separate services.

---

## 2. Technology Stack

| Concern | Recommendation | Why |
|---|---|---|
| **Backend framework** | **FastAPI** (Python 3.12) | Already the frontend's own stated target stack (`SUPPORTED_TECH` in `UploadProject.tsx`, Login page copy). Async-native, Pydantic request/response validation maps almost 1:1 onto the frontend's existing TypeScript interfaces, and Python has by far the richest static-analysis/security tooling ecosystem (pylint, bandit, radon, pip-audit) that the Analysis Engine needs to shell out to anyway. |
| **Database** | **PostgreSQL 16** | The domain is genuinely relational (`Project 1→N ValidationJob 1→1 ValidationReport 1→N Finding`). JSONB columns cover the few places we want schema flexibility (raw tool output) without going full-NoSQL. Free tiers exist everywhere (Supabase, Neon, Railway) for MVP hosting, and it scales into production without a migration to a different engine. |
| **ORM / migrations** | **SQLAlchemy 2.0 (ORM) + Pydantic (API schemas, kept separate) + Alembic** | SQLModel (Pydantic+SQLAlchemy fusion) was considered — it's less boilerplate, but conflating persistence models with API response models makes it harder to keep the API shape locked to the frontend's types while the DB schema evolves independently. Keeping them separate costs a bit more code and buys that independence, which matters here specifically because the API's job is to match a contract it doesn't own. |
| **Job queue** | **Celery + Redis** (broker and result backend) | The pipeline is a **sequential chain with retry needs at every stage** — exactly Celery's `chain`/`chord` primitives. Celery's maturity means retry/backoff, dead-letter handling, and per-task time limits are configuration, not code you write yourself. Flower gives free operational visibility. Trade-off acknowledged: more operational surface than a minimal queue like `arq`/RQ — flagged as Open Question 2. |
| **Cache** | **Redis** (same instance, different DB index) | One piece of infrastructure serves three purposes for an MVP: Celery broker, Celery result backend, and general app cache (e.g. dashboard summary, rate-limit counters). Not worth running a separate cache service yet. |
| **Object/file storage** | **S3 API via `boto3`** — **MinIO** for local/dev, **S3 or Cloudflare R2** for production | S3's API is the de facto standard; MinIO speaks it exactly, so local dev and production use identical code paths. R2 is worth preferring over S3 in production for its zero egress fees, relevant once sandbox logs/artifacts add up. |
| **Containerization (app itself)** | **Docker Compose** for local dev (API, worker, Postgres, Redis, MinIO); a single container image per process type for deployment | Standard, matches the product's own stated stack, keeps dev/prod parity. |
| **Sandboxing (untrusted code execution)** | **MVP: hardened Docker containers** (network disabled, capped CPU/mem/pids, read-only rootfs, non-root, seccomp, wall-clock timeout) on a host physically/logically separate from the DB. **Production-hardening path: gVisor or Firecracker-based isolation (e.g. Kata Containers), or a managed isolated-execution provider (e.g. E2B)** if the team doesn't want to operate microVM infrastructure itself. | Plain Docker containers share the host kernel — a container escape is "one kernel exploit away." That's an acceptable, well-understood risk for an MVP with hardened flags and a genuinely resource-capped, network-off container; it is **not** acceptable as the permanent answer once AIRS is running other people's AI-generated code in production. See §8 for the full threat model — this is the single most important section in this document. |
| **Runtime load generation** | **k6** (invoked as a subprocess from the worker, JSON output) | Scriptable, produces exactly the percentile/latency numbers the frontend's `RuntimeAnalysisSummary` type needs, and its JSON summary output is trivial to parse into that shape. Chosen over Locust because we don't need Python-side load-generation logic — we need a bounded, repeatable, subprocess-invokable tool with clean structured output. |
| **AI provider integration** | **Anthropic Claude, via the official `anthropic` Python SDK**, behind a thin `AIExplanationProvider` interface | Matches the product's own principle (§13): AI receives *already-computed* structured findings and produces text, never a number. A narrow interface (one method: `explain(findings) -> ExplanationResult`) means the provider is swappable without touching the pipeline. |
| **Authentication** | **`fastapi-users`** (JWT access + refresh tokens) | Batteries-included registration/login/password-reset/JWT, with OAuth (GitHub) as a documented add-on later — relevant since the frontend's Upload page already has an "Import GitHub Repository" affordance. Avoids hand-rolling password hashing/token rotation for a security-sensitive surface. |
| **Logging** | **`structlog`** (structured JSON logs) | Every log line should be machine-parseable and correlate to a `job_id`/`request_id` from day one — cheap to set up now, expensive to retrofit later. |
| **Observability** | **MVP: structured logs + `prometheus-fastapi-instrumentator`** for basic request metrics. **Defer distributed tracing (OpenTelemetry) to Phase 6+**, when the pipeline's async/worker behavior is complex enough to need it. | Don't stand up a tracing backend before there's a multi-hop async pipeline worth tracing. |

---

## 3. Backend Modules

**Decision: modular monolith.** One FastAPI codebase, one deployable API process, plus Celery worker processes running the *same* codebase. Nothing here starts as a separate network service.

```
app/
  api/                 ← FastAPI routers (thin — parse request, call a service, shape response)
    auth.py
    projects.py
    validation.py
    reports.py
    dashboard.py
  services/             ← the actual logic, framework-agnostic
    auth_service.py
    user_service.py
    project_service.py
    upload_service.py
    validation_job_service.py
    report_service.py
  analysis/             ← the Analysis Engine (see §9–§11)
    static/
      base.py            (AnalyzerAdapter protocol)
      pylint_adapter.py
      bandit_adapter.py
      radon_adapter.py
    dependencies/
      base.py            (DependencySourceAdapter protocol)
      osv_adapter.py
    sandbox/
      runner.py          (Docker SDK isolation logic)
      cleanup.py
    runtime/
      load_test.py       (k6 invocation)
      resource_sampler.py
    signals/
      aggregator.py       (Signal Aggregation Engine, §12)
      scoring_profile.py  (versioned weights config)
    ai/
      explanation_provider.py  (Anthropic-backed, behind an interface)
  worker/
    celery_app.py
    tasks.py             (the pipeline chain: one Celery task per stage)
  models/                ← SQLAlchemy ORM models
  schemas/                ← Pydantic request/response models (shaped to match src/types/*.ts)
  db/
  main.py                 ← FastAPI app entrypoint
```

| Module | Responsibility | Stays in monolith, or becomes a worker? |
|---|---|---|
| Auth Service | Register/login/token issuance/session | API process only |
| User Service | Current-user profile | API process only |
| Project Service | CRUD on `Project`, ownership checks | API process only |
| Upload/File Service | Accept archive or GitHub ref, store it, kick off language/framework detection | API process triggers it; heavy detection work runs as a worker task |
| Validation Job Service | Create job, read job/stage state, cancel | API process reads/writes DB; the *execution* of stages is worker-only |
| Static Analysis Service | Run tool adapters for the detected language | **Worker** (subprocess-heavy, can take seconds–minutes) |
| Dependency Validation Service | Query OSV/npm-audit/etc., normalize | **Worker** |
| Sandbox Execution Service | Build+run the project in an isolated container | **Worker**, and the first candidate to move to dedicated, isolated hardware (see §15) |
| Runtime Monitoring Service | Load-test + sample the sandboxed container | **Worker**, runs immediately after Sandbox Execution in the same task chain (needs the container alive) |
| Signal Aggregation Engine | Deterministic rollup of all findings into `EngineeringSignals` | **Worker** (pure CPU-bound Python, no I/O — cheap, but kept in the same task chain for ordering, not because it needs worker resources) |
| AI Explanation Service | One bounded call to Claude per job | **Worker** (network I/O, needs its own timeout independent of the rest of the pipeline) |
| Report Service | Assemble the final `ValidationReport` row, serve it to the API | Assembly happens in the worker (last pipeline step); *reading* a report is API-process-only |

Nothing here needs to be a separate microservice for the MVP. The one component worth calling out as "will eventually need its own service" is **Sandbox Execution** — it is the only piece with a materially different security posture (must run on hardware you're willing to sacrifice) and a materially different resource profile (bursty, container-heavy) from everything else. See §15.

---

## 4. Validation Job Lifecycle

### Stage sequence (backend-authoritative)

```
CREATED
  ↓  (enqueued to Celery)
QUEUED
  ↓
STATIC_ANALYSIS
  ↓
DEPENDENCY_VALIDATION
  ↓
SANDBOX_EXECUTION
  ↓
RUNTIME_ANALYSIS
  ↓
SIGNAL_AGGREGATION
  ↓
DEPLOYMENT_ASSESSMENT       ← deterministic verdict mapping (score → "Ready for Staging" etc.)
  ↓
AI_EXPLANATION
  ↓
REPORT_GENERATED
  ↓
COMPLETED
```

Terminal, non-happy-path states: **`FAILED`** (a stage errored and could not be retried into success) and **`CANCELLED`** (user-initiated). Both are terminal — no further stage transitions happen after either.

This is a **superset** of the frontend's current `PipelineStage` union — see Open Question 1 for how that gap gets closed before Phase 4 starts.

### Job creation

1. `POST /projects/{project_id}/validation` — API process validates the project exists and is owned by the caller, creates a `ValidationJob` row in `CREATED`, creates the child `ValidationStage` rows (one per stage above, all `pending`), enqueues `run_pipeline.delay(job_id)`, and returns the job **immediately** (`202 Accepted`) with `currentStage = "queued"`.
2. The API never runs pipeline code itself — enqueue-and-return is the entire job-creation responsibility of the API process.

### Queueing and worker processing

- Celery picks up `run_pipeline(job_id)` on any available worker.
- Implemented as a **Celery `chain`**: `static_analysis.s(job_id) | dependency_validation.s(job_id) | sandbox_execution.s(job_id) | runtime_analysis.s(job_id) | signal_aggregation.s(job_id) | deployment_assessment.s(job_id) | ai_explanation.s(job_id) | generate_report.s(job_id)`.
- Each task, on entry: marks its `ValidationStage` row `in_progress` with `started_at`; on success: `completed` with `completed_at` and a `detail` string (mirrors the frontend's existing `StageEvent.detail` field, e.g. `"212 files scanned · 3 high-severity findings"`); on unrecoverable error: `failed` with an error summary, and the chain is configured to stop (via Celery's `link_error`) rather than continue with a job it can no longer trust.
- Each task carries **its own timeout** (Celery `soft_time_limit`/`time_limit`), tuned per stage — sandbox execution and AI explanation get the most generous limits; static analysis and signal aggregation get tight ones.

### Progress storage

- `ValidationStage` (one row per stage per job) is the source of truth for progress — not a single "percent complete" integer. This mirrors the frontend's own model (`ValidationJob.stages: StageEvent[]`) exactly, so the API's job-detail response is a near-direct serialization of these rows.
- `ValidationJob.current_stage` is denormalized onto the job row itself for fast reads (avoids a join on every poll), updated transactionally alongside the relevant `ValidationStage` write.

### How the frontend receives progress

- Polling, unchanged from what's already built: `GET /validation/{job_id}` returns the current `ValidationJob` + `stages[]`, and the frontend's existing `refetchInterval` (2s) keeps calling it until `isJobTerminal()`. **No new transport is required for the MVP.** SSE/WebSocket push is a documented future optimization (Open Question 9), not a blocker.

### Retries

- Transient, tool-level failures (e.g., OSV.dev API timeout, a flaky subprocess crash) retry automatically via Celery's `autoretry_for` with exponential backoff, **within** a stage — capped at 3 attempts. This is invisible to the job's `ValidationStage` status (still shows `in_progress` during retries).
- A stage that exhausts its retries transitions its `ValidationStage` to `failed` and the whole `ValidationJob` to `FAILED`, with `stages[].detail` carrying the last error for display (the frontend's `ProgressTimeline`/`AnalysisProgress` page already renders a `failed` status per stage — no frontend change needed here beyond what's already built for the `AnalysisStep`/`StageEvent` status enum).
- Jobs are **not** silently retried in full from `CREATED` — a failed job stays failed; the user re-triggers a fresh `ValidationJob` (matches the existing "Start Analysis" UX, which already creates a new job each time).

### Cancellation

- `POST /validation/{job_id}/cancel` — sets `ValidationJob.outcome = "cancelled"` immediately (so the frontend's `isJobTerminal()` check — which already checks `outcome !== null` — starts short-circuiting polling right away) and calls `celery_app.control.revoke(task_id, terminate=True)`.
- If the job was mid–`SANDBOX_EXECUTION`, cancellation must also **force-remove the running sandbox container** — this is not optional cleanup, it's the same code path the sandbox janitor uses (§8) to guarantee no orphaned untrusted-code containers survive a cancel.

---

## 5. Database Domain Model

MVP entity set — deliberately **not** every entity named in the prompt. Each inclusion/exclusion is justified below.

| Entity | Included in MVP? | Reasoning |
|---|---|---|
| `User` | ✅ | Needed for auth from day one (Open Question 10 covers whether multi-tenancy is real for MVP). |
| `Project` | ✅ | Direct backend of the frontend's `Project` type. |
| `ProjectFile` | ✅ | One row per *upload event* (not per project) — a project can be re-validated after code changes, and each `ValidationJob` should reference exactly which snapshot it validated, for reproducibility. |
| `ValidationJob` | ✅ | Direct backend of the frontend's `ValidationJob` type. |
| `ValidationStage` | ✅ | Normalized, not JSONB-on-job — needed for per-stage timestamps/retry-count/error detail and for later cross-job analytics ("which stage fails most often"). This is also the audit trail the product principle ("explainable and auditable") demands. |
| `AnalysisResult` | ✅ | Raw tool output (one row per tool run per job) — required to "preserve the underlying evidence behind every confidence assessment" (explicit product principle in §12 of the brief). Without this, a `deploymentConfidence` number is unauditable. |
| `Finding` | ✅ | The atomic normalized issue (severity, category, file/line, source tool, rule id). **Collapsed with "Recommendation" for MVP** — see below. |
| `ValidationReport` | ✅ | Direct backend of the frontend's `ValidationReport` type. `EngineeringSignals` is stored as columns (or one JSONB column) directly on this row, matching the frontend's "always fully populated" expectation. |
| `AIExplanation` | ✅, **as its own table**, not a text column on `ValidationReport` | Auditability (§13) requires storing the prompt, model, input payload, latency, and failure state alongside the output text — a single text column can't hold that, and the brief explicitly asks how this gets stored for audit. `ValidationReport.aiExplanation` (the frontend field) is served as the latest linked `AIExplanation.output_text`. |
| `AuditLog` | ✅, minimal | Explicitly required by both the product principle ("explainable and auditable") and §14 (security/audit logging). Kept intentionally narrow: `actor_id, action, entity_type, entity_id, metadata (jsonb), created_at`. |
| `EngineeringSignal` (separate table) | ❌ deferred | `EngineeringSignals` doesn't vary in shape (always the same 11 fields) and doesn't need row-per-signal normalization. The `readinessTrend`/`TrendPoint[]` the frontend charts need is derivable by querying `ValidationReport` rows for a project over time (`generated_at`, `deployment_confidence`, `security_score`, `runtime_stability` is enough) — no separate table earns its keep yet. |
| `Recommendation` (separate from `Finding`) | ❌ deferred | The brief's own idea of "Finding" (raw evidence) vs "Recommendation" (curated, deduped, prioritized) is a real distinction, but building the dedup/curation layer now is premature — a single `Finding` table with `severity`, `category`, `effort`, `title`, `description` already serves exactly what the frontend's `Recommendation` type needs. Revisit when findings volume makes deduplication necessary. |
| `UsageRecord` | ❌ deferred | No billing/plan features exist yet (the frontend's Settings page "Billing"/"Usage" menu items are inert placeholders). Design the seam (every completed `ValidationJob` *could* emit a usage event) but don't build the table until there's a feature that reads it. |

### Entity detail

**`User`**
- Fields: `id, email, hashed_password, name, role, created_at`.
- Relationships: 1→N `Project` (owner).
- Lifecycle: created at registration; soft-delete only (never hard-delete, for audit-log referential integrity).

**`Project`**
- Fields: `id, owner_id, name, description, repository, language, framework, tech_stack (jsonb array), lines_of_code, created_at, latest_job_id (nullable FK), latest_report_id (nullable FK)`.
- Relationships: belongs to `User`; 1→N `ValidationJob`; 1→N `ProjectFile`.
- Lifecycle: created on upload; `latest_job_id`/`latest_report_id` updated transactionally whenever a job reaches `REPORT_GENERATED`. Mirrors the frontend's already-denormalized `Project.latestJobId`/`latestReportId`/`deploymentConfidence` fields exactly (see `src/types/project.ts` — this denormalization pattern was already decided by the frontend, the backend just needs to keep those columns in sync).

**`ProjectFile`**
- Fields: `id, project_id, storage_key, original_filename, size_bytes, checksum_sha256, source ("zip"|"github"), source_ref, created_at`.
- Relationships: belongs to `Project`; referenced by `ValidationJob.project_file_id`.
- Lifecycle: created at upload time, immutable thereafter (a new upload creates a new row, never mutates an old one — reproducibility).

**`ValidationJob`**
- Fields: `id, project_id, project_file_id, status (enum: CREATED…COMPLETED/FAILED/CANCELLED), current_stage, outcome (nullable: passed/failed/cancelled), started_at, completed_at, report_id (nullable FK), created_by`.
- Relationships: belongs to `Project` and `ProjectFile`; 1→N `ValidationStage`; 1→1 `ValidationReport` (once generated).
- Lifecycle: see §4 in full.

**`ValidationStage`**
- Fields: `id, job_id, stage (enum), status (pending/in_progress/completed/failed), started_at, completed_at, detail (text), error (nullable text), retry_count`.
- Relationships: belongs to `ValidationJob`.
- Lifecycle: all rows created (as `pending`) at job creation; updated in place as the Celery chain progresses.

**`AnalysisResult`**
- Fields: `id, job_id, stage, tool_name, status, raw_output (jsonb), started_at, completed_at, duration_ms`.
- Relationships: belongs to `ValidationJob`; 1→N `Finding` extracted from it.
- Lifecycle: one row per tool invocation; immutable once written (the evidence trail).

**`Finding`**
- Fields: `id, job_id, analysis_result_id (nullable — some findings come from runtime, not a static tool), severity (critical/high/medium/low), category (security/architecture/maintainability/dependency/runtime), title, description, source_tool, rule_id (nullable), file_path (nullable), line_number (nullable), effort (small/medium/large)`.
- Relationships: belongs to `ValidationJob`, optionally to `AnalysisResult`.
- Lifecycle: created during the relevant analysis stage; read (not modified) by Signal Aggregation and Report assembly. This is what the frontend's `ValidationReport.recommendations: Recommendation[]` is served from directly.

**`ValidationReport`**
- Fields: `id, job_id, project_id, generated_at, lines_analyzed, cloud_cost_risk, score_delta_since_last_run, scoring_profile_version, signals (jsonb, shape = frontend's `EngineeringSignals`), static_analysis_summary (jsonb), dependency_summary (jsonb), runtime_analysis_summary (jsonb)`.
- Relationships: belongs to `ValidationJob`; has-one `AIExplanation` (latest); references `Finding` rows via `job_id`.
- Lifecycle: created once, at `REPORT_GENERATED`; immutable after creation (re-running validation creates a *new* `ValidationJob` + `ValidationReport`, never mutates an old report — history/trend depends on this).

**`AIExplanation`**
- Fields: `id, report_id, model_name, prompt_template_version, input_payload (jsonb), output_text, latency_ms, status (ok/error/timeout), error (nullable), created_at`.
- Relationships: belongs to `ValidationReport`.
- Lifecycle: one row per attempt (a retried AI call creates a new row, not an update — full audit trail of every attempt, successful or not).

**`AuditLog`**
- Fields: `id, actor_id (nullable, for system-initiated actions), action, entity_type, entity_id, metadata (jsonb), created_at`.
- Relationships: loosely coupled by `entity_id`/`entity_type` (no FK constraint, so it survives entity deletion).
- Lifecycle: append-only, never updated or deleted.

---

## 6. API Contract Overview

Every endpoint below exists because a frontend hook already needs it — nothing here is speculative. All routes require a valid access token (`Authorization: Bearer <token>`) unless marked public. All responses are shaped to match the corresponding frontend TypeScript type exactly (§16 makes this mapping explicit).

### Auth

**`POST /auth/login`** *(public)*
- Request: `{ email: string, password: string }`
- Response `200`: `{ access_token: string, refresh_token: string, token_type: "bearer" }`
- Errors: `401` invalid credentials, `422` validation error.

**`POST /auth/logout`**
- Request: none (token in header)
- Response `204`: no content — revokes the refresh token server-side.

**`GET /auth/me`**
- Response `200`: `User` shape (`id, name, initials, email, role`) — exactly `src/types/user.ts`.
- Errors: `401` if token missing/expired.
- Backs `UserService.getCurrent()` → `AuthContext`.

### Projects

**`POST /projects`**
- Request: `multipart/form-data` (zip upload) **or** `{ name, source: "github", sourceRef: string }` (JSON) — mirrors `UploadProjectInput` in `src/types/project.ts`.
- Response `201`: `Project` shape.
- Backs `ProjectService.upload()`.
- Errors: `422` invalid archive/ref, `413` file too large, `409` duplicate name (if enforced).

**`GET /projects`**
- Query: none for MVP (pagination deferred — see Open Questions).
- Response `200`: `Project[]`.
- Backs `ProjectService.list()`.

**`GET /projects/{project_id}`**
- Response `200`: `Project`.
- Errors: `404` not found or not owned by caller.
- Backs `ProjectService.getById()`.

### Validation

**`POST /projects/{project_id}/validation`**
- Request: empty body.
- Response `202`: `ValidationJob` shape, `currentStage: "queued"`.
- Backs `AnalysisService.start()` / `useStartValidation`.
- Errors: `404` project not found, `409` if a job is already running for this project (one active job per project at a time — see Open Questions).

**`GET /validation/{job_id}`**
- Response `200`: `ValidationJob` shape (including `stages[]`).
- Backs `AnalysisService.getJob()` / `useValidationJob` (polled every 2s by the frontend).
- Errors: `404`.

**`POST /validation/{job_id}/cancel`**
- Response `200`: updated `ValidationJob` (`outcome: "cancelled"`).
- Errors: `404`, `409` if already terminal.

**`GET /validation`**
- Query: `?project_id=` (optional filter), `?limit=` (default 50).
- Response `200`: `ValidationHistoryEntry[]` — backs `ReportService.listHistory()` / the History page.

### Reports

**`GET /reports/{report_id}`**
- Response `200`: `ValidationReport` shape.
- Backs `ReportService.getById()`.

**`GET /projects/{project_id}/reports/latest`**
- Response `200`: `ValidationReport` (the project's most recent completed report).
- Errors: `404` if the project has never completed a validation run.
- Backs `ReportService.getByProjectId()` (used by the Report page's `?project=` search param, and by Detailed Metrics).

### Dashboard

**`GET /dashboard/summary`**
- Response `200`: `DashboardSummary` shape (`src/types/report.ts`) — computed **server-side** in one query, per the code comment already in `useDashboardSummary.ts` suggesting this is where the composition belongs.
- Backs `useDashboardSummary()`.

That's 13 endpoints total. Nothing about "projects list with filters," "user management," "team/org endpoints," etc. — none of that exists in the frontend today, so none of it belongs in the MVP API surface.

---

## 7. Sandbox Architecture

This is the highest-risk component in the system, so it gets its own explicit threat model rather than a feature list.

### Two different security concerns — do not conflate them

1. **Security *analysis of* the uploaded application** — this is a *finding*, produced by Static Analysis / Dependency Validation (e.g., "this app has a SQL injection vulnerability"). It's a product feature, and it's covered in §9–§10.
2. **Security *of the AIRS execution environment itself*** — this is about preventing the act of *running* someone's code from harming AIRS, other users' data, or the host infrastructure, regardless of what that code contains. This section is entirely about #2.

An app can score badly on #1 (lots of findings) while being completely safe under #2 (properly contained). An app can look clean on #1 while attempting something dangerous under #2 (e.g., a "clean" app whose test suite forks a process bomb). The sandbox must defend against #2 unconditionally, independent of what static analysis concluded.

### Threat model

| Threat | Mitigation |
|---|---|
| Infinite loop / runaway process | Hard wall-clock timeout per container (e.g. 10 min default), enforced by the *orchestrator* (not trusted to the code inside), escalating `SIGTERM` → `SIGKILL` |
| Fork bomb | cgroup `pids-limit` (e.g. 256) on the container |
| Memory exhaustion | cgroup memory limit (e.g. 512MB–1GB) with OOM-kill, no swap |
| CPU monopolization | cgroup CPU quota (e.g. 1 vCPU equivalent) |
| Outbound network abuse (data exfiltration, becoming a spam/DoS relay, cryptomining callbacks) | **Network disabled by default** (`--network none`). If the runtime test genuinely needs the app to reach something, that's a narrow, explicitly-declared exception (e.g. loopback-only to the load-test harness), never open internet |
| Reading/tampering with the host filesystem | Read-only root filesystem, no bind mounts from the host, non-root container user, no `--privileged`, all Linux capabilities dropped except the minimum needed to run a process |
| Kernel-level container escape | **Acknowledged as the residual risk of plain Docker.** Mitigated in the MVP by running sandbox containers on a host that holds no secrets and no direct DB access (blast-radius containment), and flagged as the reason to move to gVisor/Firecracker/a managed provider before handling untrusted code at real scale (Open Question 3) |
| Malicious *build* step (the build, not just the run, is untrusted — `npm install` can run arbitrary postinstall scripts) | The build stage runs under the **same** container constraints as the run stage — there is no "trusted build, sandboxed run" split. Build and run both happen inside the isolated container. |
| Secrets leaking into the sandbox | The sandbox container receives **zero** AIRS environment variables/secrets. If the target app needs env vars to boot, only non-secret placeholder values (declared by the user, or safe defaults like `PORT=8000`) are injected — never real credentials, never the AIRS DB connection string, never the AI provider key |
| Orphaned containers surviving a crash/cancel | A **janitor task** (scheduled Celery beat job, e.g. every 5 min) force-removes any sandbox container older than its expected max lifetime, independent of whether the owning pipeline task is still alive — this is the safety net under the "normal" cleanup path (try/finally around every sandbox run) |
| Disk exhaustion from container image layers/artifacts | Disk quota per container; sandbox images pruned on a schedule; artifacts written to object storage (not left on the worker's local disk) then the container is removed |
| Resource exhaustion of the *host* from many concurrent jobs | A host-level cap on concurrent sandbox containers, independent of per-container limits — Celery worker concurrency for the `sandbox_execution` queue is explicitly bounded, separate from other queues |

### Execution flow

```
1. Worker pulls job → downloads ProjectFile from object storage
2. Build image inside a fresh, constrained container (no network,
   capped resources) — this IS the untrusted step, treated as such
3. On successful build: run the container (same constraints), wait
   for a health check on its exposed port (bounded wait, e.g. 30s)
4. Runtime Monitoring (§10) attaches: load test + resource sampling
5. On timeout, crash, or test completion: capture logs/exit code,
   stop the container
6. finally: force-remove the container and any anonymous volumes,
   unconditionally — this runs even if steps 3–5 raised
```

### MVP vs production posture

- **MVP:** Docker Engine + Docker SDK for Python, all constraints above applied via `docker-py`'s container-create parameters (`network_mode`, `mem_limit`, `nano_cpus`, `pids_limit`, `read_only`, `cap_drop`, `security_opt=["no-new-privileges"]`, `user="1000:1000"`), on a worker host that is not the API/DB host.
- **Production hardening path:** evaluate **gVisor** (`runsc` runtime — drop-in with Docker, userspace kernel interposition) or **Firecracker/Kata Containers** (microVM-level isolation) before onboarding untrusted users at scale, or evaluate a managed isolated-execution provider (e.g. **E2B**, purpose-built for exactly "run AI-generated code safely") to avoid operating that infrastructure at all. This is Open Question 3 — it's a cost/build-vs-buy decision, not an architecture decision this document can make unilaterally.

---

## 8. Analysis Architecture (Static Analysis)

Extensible by design — never hardcoded to one tool or language.

```
AnalyzerAdapter (Protocol / ABC)
    language: str
    async def run(self, project_path: Path) -> RawToolOutput
    def normalize(self, raw: RawToolOutput) -> list[Finding]
         │
         ├── PylintAdapter     (language="python")
         ├── BanditAdapter     (language="python", category="security")
         ├── RadonAdapter      (language="python", category="maintainability")
         ├── ESLintAdapter     (language="javascript"/"typescript")
         └── ... future adapters, same interface
                 ↓
        StaticAnalysisOrchestrator
        - looks up Project.language/framework
        - selects the registered adapters for that language
        - runs them (concurrently where safe)
        - normalizes + merges into Finding rows, tagged by category
                 ↓
          Finding[] persisted, AnalysisResult[] persisted (raw output)
```

Adding a new tool is: write one `AnalyzerAdapter` subclass, register it in `ANALYZER_REGISTRY[language]`. The orchestrator, the DB schema, and every downstream consumer (Signal Aggregation, Report) are unaffected. MVP implements exactly the tools already implied by the frontend's `SUPPORTED_TECH` copy (Python: pylint, bandit, radon) — ESLint/npm-audit adapters are the documented next step when JS/TS support is prioritized, not built speculatively now.

---

## 9. Dependency Validation

Same adapter pattern as §8, applied to vulnerability data instead of static analysis — AIRS **aggregates and normalizes**, it does not attempt to build its own vulnerability database.

```
DependencySourceAdapter (Protocol)
    async def scan(self, project_path: Path) -> RawScanOutput
    def normalize(self, raw: RawScanOutput) -> list[Finding]
         │
         ├── OSVAdapter        (OSV.dev API — free, language-agnostic, MVP default)
         ├── PipAuditAdapter   (Python-specific, complements OSV)
         ├── NpmAuditAdapter   (JS/TS-specific, future)
         └── SnykAdapter       (future, if a paid tier is ever justified)
                 ↓
        DependencyAggregator
        - runs every adapter registered for the project's language
        - dedupes findings for the same package+CVE across sources
        - produces DependencySummary (totalDependencies, outdated,
          vulnerable, unmaintained) — exact shape of the frontend's
          DependencySummary type in src/types/report.ts
```

MVP ships with **OSV only** (free, no API key, covers the vast majority of ecosystems) — additional sources are additive, not a redesign.

---

## 10. Runtime Monitoring

Nothing here is fabricated — this section designs the mechanism that *produces* the numbers, not the numbers themselves.

```
1. Sandbox container from §7 is running and has passed its health check
2. Load generator: invoke k6 as a subprocess against the container's
   exposed port — a bounded script (fixed duration, fixed virtual-user
   count, hits "/" plus any auto-discovered routes e.g. from an
   OpenAPI schema if the target is a FastAPI/Express app; else just "/")
3. Concurrently: a resource sampler polls `docker stats --no-stream`
   (or reads the container's cgroup v2 pseudo-files directly) on a
   fixed interval (e.g. every 2s) for the duration of the load test
4. Capture stdout/stderr and the container's exit code throughout —
   a non-zero exit or unexpected termination during the test IS a
   runtime finding (a crash), independent of the load test's own results
5. k6's JSON summary output maps directly onto RuntimeAnalysisSummary:
   - p95 response time  → k6 http_req_duration p(95)
   - apiSuccessRatePercent → 1 - k6 http_req_failed rate
   - errorRatePercent     → k6 http_req_failed rate
   - cpuUsagePercent / memoryUsagePercent → averaged from the sampler
   - timeSeries[]          → the sampler's raw per-interval readings,
                              shaped as TimeSeriesPoint[] (src/types/common.ts)
6. Container is stopped and removed (§7's cleanup path)
```

If the app never becomes healthy (fails its health check), Runtime Monitoring records that as a `Finding` (category `runtime`, severity `critical`) and produces a `RuntimeAnalysisSummary` reflecting zero successful requests — it does not fabricate placeholder numbers, and it does not block the pipeline (Signal Aggregation still runs, just with a very low `runtimeStability`).

---

## 11. Engineering Signal Model

All 11 fields of the frontend's `EngineeringSignals` (`src/types/report.ts`), classified by how they're produced:

| Signal | Source | Classification |
|---|---|---|
| `securityScore` | Static analysis (Bandit) + dependency findings (OSV), weighted by severity | **Measured → deterministically aggregated** |
| `dependencyHealth` | Dependency Validation summary (outdated/vulnerable/unmaintained ratios) | **Measured → deterministically aggregated** |
| `runtimeStability` | Runtime Monitoring (error rate, crash detection, health-check success) | **Measured → deterministically aggregated** |
| `resourceEfficiency` | Runtime Monitoring (CPU/memory used vs. allocated) | **Measured → deterministically aggregated** |
| `architectureHealth` | Static analysis complexity/coupling metrics (Radon) | **Measured → deterministically aggregated** (heuristic *thresholds*, not AI) |
| `maintainability` | Complexity + duplication + lint density | **Measured → deterministically aggregated** |
| `technicalDebtScore` | Derived from maintainability + architecture + finding density over time | **Aggregated** (a rollup of other deterministic signals) |
| `criticalFindingsCount` | Direct count of `Finding` rows where `severity = critical` | **Pure measurement** — no aggregation logic at all |
| `humanAttentionRequiredCount` | Count of findings above a configured severity/effort threshold | **Deterministic rule**, not AI |
| `deploymentConfidence` | Weighted rollup of every signal above, via the Signal Aggregation Engine (§12) | **Aggregated — the core deterministic output of the whole system** |
| `validationStatus` | Threshold mapping from `deploymentConfidence` + hard gates (e.g. any critical security finding forces "Not Ready") | **Deterministic rule** |

**None of the 11 signals are AI-generated.** This is not a simplification for the MVP — it is the stated, permanent product principle. The only AI-generated artifact anywhere in the system is `AIExplanation.output_text` (free text), which is never read back into any signal calculation.

---

## 12. Signal Aggregation

```
Static Signals ──┐
Dependency Signals ─┤
Runtime Signals ────┼──► Normalization ──► Aggregation ──► Deployment Confidence
Security Signals ───┤      (0–100 scale        (weighted           + Validation
Architecture ───────┤       per category)       sum + hard          Status
Maintainability ─────┤                           gates)
Tech Debt Signals ──┘
```

**Where scoring rules live:** a **versioned `ScoringProfile`** — for MVP, a config file (`scoring_profile_v1.yaml`) checked into the repo and loaded at worker startup; not hardcoded `if/else` scattered through Python. Every `ValidationReport` records `scoring_profile_version`, so a report's exact scoring logic is always reconstructable — this is the "preserve the underlying evidence" requirement made concrete. When profiles need non-engineer tuning or A/B comparison, the same shape moves into a `scoring_profiles` DB table without changing anything that reads it.

**Illustrative starting formula** (weights are placeholders, explicitly not calibrated against real data yet — see Open Question 5):

```
deployment_confidence =
    0.30 × security_score
  + 0.20 × runtime_stability
  + 0.20 × architecture_health
  + 0.15 × dependency_health
  + 0.15 × maintainability

# then hard gates override the weighted sum:
if critical_findings_count > 0:
    deployment_confidence = min(deployment_confidence, 40)
if runtime_stability < 30:  # app didn't reliably boot
    deployment_confidence = min(deployment_confidence, 50)

validation_status =
    "Production Ready"    if deployment_confidence >= 90 and critical_findings_count == 0
    "Ready for Staging"   if deployment_confidence >= 75
    "Needs Improvement"   if deployment_confidence >= 50
    "Not Ready"           otherwise
```

**Do not calibrate these weights from intuition alone in production** — Open Question 5 asks explicitly what real evaluation data (labeled "this project was/wasn't actually production ready") will exist to validate them.

---

## 13. AI Explanation Boundary

```
Input to AI  (structured, already computed):
{
  "signals": EngineeringSignals,         ← final numbers, already decided
  "findings": Finding[],                  ← the evidence
  "stage_summaries": {...}                ← what happened at each pipeline stage
}
        ↓
   AIExplanationProvider.explain(input)
        ↓
Output from AI (text/structured, descriptive only):
{
  "summary": str,                         ← the aiExplanation field
  "prioritized_findings": [finding_id...] ← ordering suggestion, not new findings
}
```

- AI **receives** validated engineering findings/signals. It never sees raw project source directly for scoring purposes — only the already-normalized findings.
- AI **produces**: a plain-language explanation, a summary, a suggested prioritization of existing findings, and a "what needs human attention" framing. It **cannot** create a new `Finding`, change a `severity`, or alter any `EngineeringSignals` value — those fields are not writable from the AI explanation code path at all (enforced by the service layer, not just convention).
- **Failure handling:** the `AI_EXPLANATION` stage has its own timeout, independent of the rest of the pipeline. If the AI call fails or times out, the job does **not** fail — it proceeds to `REPORT_GENERATED` with a deterministic fallback string (e.g. "AI summary unavailable — see findings below") and an `AIExplanation` row with `status: "error"`. AI is explicitly not on the critical path for the score existing; it's only on the critical path for the summary text existing.
- **Auditability:** every attempt (successful or not) is a new `AIExplanation` row — `model_name`, `prompt_template_version`, `input_payload`, `output_text`, `latency_ms`, `status`, `error`. This is enough to answer "what exactly did the AI see and say for this report" months later, and to detect prompt-version regressions if explanation quality changes after a prompt edit.

---

## 14. Security Architecture

| Area | Approach |
|---|---|
| **Authentication** | JWT access (short-lived, ~15 min) + refresh (rotated on use), via `fastapi-users`. |
| **Authorization** | Every `Project`/`ValidationJob`/`ValidationReport` query is scoped by `owner_id` **at the query layer**, not just checked after fetching — a stray unscoped query is a data leak, so ownership filtering lives in the service layer's base query helpers, not ad hoc per-route. |
| **Uploaded files** | Max archive size enforced before full download completes; extraction guards against zip-slip (path traversal via `../` entries) and zip bombs (max extracted size / max file count checked *during* extraction, not after); rejected archives never reach the sandbox. |
| **Project isolation** | Storage keys namespaced by `project_id`/`owner_id` — no guessable cross-project object paths; DB rows scoped by owner as above. |
| **Sandbox execution** | Covered fully in §7. |
| **Secrets** | Application secrets (DB URL, AI provider key, JWT signing key) via environment variables / a secrets manager in production; never logged (structlog processors redact known secret-shaped keys); never passed into sandbox containers. |
| **API security** | HTTPS only; CORS locked to the known frontend origin(s); every request/response validated by Pydantic; standard security headers (HSTS, X-Content-Type-Options, etc.). |
| **Rate limiting** | Per-user and per-IP limits, with `POST /projects` and `POST /projects/{id}/validation` limited more aggressively than reads — each validation job is expensive (a full sandbox run), making job-creation a meaningful DoS/cost-abuse vector specific to this product, not a generic API concern. |
| **Audit logging** | `AuditLog` table (§5) — project created, validation started/cancelled, report viewed. Append-only. |
| **Data isolation** | No shared global mutable state between users' jobs; Celery tasks are pure functions of `job_id`, reading everything they need from the DB rather than from in-memory state that could leak between tasks. |

---

## 15. Scalability Strategy

**MVP: modular monolith + async workers**, as designed throughout this document — one FastAPI codebase, Celery workers as separate *processes* of the same codebase, one Postgres, one Redis.

**Evolution path**, in the order it will actually become necessary:

1. **Scale worker count horizontally first** — Celery already makes "more workers" a config/deployment change, not a code change. This alone covers most early load growth.
2. **Extract Sandbox Execution onto dedicated hardware** — it's the first thing worth separating, because it has a genuinely different security posture (§7) and resource profile (bursty, container-heavy) from everything else. This is a deployment change (point a Celery queue at workers running on different machines) before it needs to be a code change.
3. **Split language-specific analysis workers** if/when JS/TS (or other language) support requires different worker images than the Python-tooling image — natural once §8/§9 grow beyond Python.
4. **Only then** consider extracting a true separate service (network API boundary) for the Analysis Engine, if organizational/team boundaries (not just load) demand it. Nothing in this document requires reaching this step.

The goal, per the brief: simple enough to build now, structured enough that steps 1–3 are *deployment* changes, not architecture rewrites.

---

## 16. Frontend Integration

**Core principle: the frontend's `src/types/*.ts` interfaces ARE the API contract.** The backend's Pydantic response models are written to serialize into exactly those shapes — not the other way around. This is what makes "mock service → real API service, zero UI rewrite" true.

| Frontend concept | Backend concept | Notes |
|---|---|---|
| `Project` (`src/types/project.ts`) | `Project` table, serialized 1:1 | Denormalized fields (`latestJobId`, `deploymentConfidence`, etc.) are real columns on the backend row too — the frontend already committed to this denormalization; the backend just has to keep it in sync transactionally. |
| `ValidationJob` + `StageEvent[]` (`src/types/validation.ts`) | `ValidationJob` + `ValidationStage` rows, joined at serialization time | The API response flattens the child rows into the `stages: StageEvent[]` array the frontend expects — the frontend never needs to know it's backed by a separate table. |
| `ValidationReport` (`src/types/report.ts`) | `ValidationReport` row + joined `Finding` rows (as `recommendations`) + latest `AIExplanation.output_text` (as `aiExplanation`) | Again, several backend tables collapse into one flat DTO — that flattening is the API layer's job, done once, in one serializer. |
| `DashboardSummary` | Computed server-side in `GET /dashboard/summary` | Already suggested by the frontend's own code comment in `useDashboardSummary.ts`. |
| `User` (`src/types/user.ts`) | `User` table | Direct mapping. |

### The actual swap mechanics

Every `*.service.ts` file already has the shape of this swap written into it as a comment (e.g. `project.service.ts`: *"Swapping to the real backend means replacing each method body with an `apiClient` call — the signatures below are the contract callers rely on and shouldn't need to change."*). Concretely, per service:

```ts
// before (current):
async list(): Promise<Project[]> {
  return mockDelay(projectsStore.list())
}

// after (once the backend above exists):
async list(): Promise<Project[]> {
  return apiClient.get<Project[]>("/projects")
}
```

No hook, no page, no component changes — `useProjects()`, `ProjectTable`, `Dashboard.tsx` etc. all keep calling `ProjectService.list()` exactly as they do today. This can happen **one service at a time** (e.g. ship `UserService` against the real `/auth/me` first, leave the rest on mocks) because each service is independent and the frontend has no shared state that assumes all-mock-or-all-real.

**Polling stays polling.** `useValidationJob`'s `refetchInterval` already does the right thing against a real, slower backend — no change needed there either. SSE/WebSocket push is a nice-to-have optimization for later (Open Question 9), never a blocker.

---

## 17. Development Phases

No implementation happens in any of these phases as part of this document — this is the roadmap this document sets up, for future approval gate-by-gate.

| Phase | Scope |
|---|---|
| **1 — Architecture** | *This document.* |
| **2 — Database + API foundation** | SQLAlchemy models, Alembic migrations, FastAPI app skeleton, health check, empty routers wired up. No business logic yet. |
| **3 — Authentication + projects** | `fastapi-users` integration, `/auth/*`, `/projects` CRUD, upload → object storage, language/framework detection. |
| **4 — Validation job infrastructure** | `ValidationJob`/`ValidationStage` models, Celery wiring, the task chain skeleton (stages that transition but don't yet do real analysis), `/validation/*` endpoints, cancellation, the janitor task. |
| **5 — Analysis tools** | Static Analysis + Dependency Validation adapters (§8–§9), `Finding`/`AnalysisResult` persistence. |
| **6 — Sandbox + runtime monitoring** | Sandbox Execution (§7) and Runtime Monitoring (§10) — the highest-risk phase, gated on Open Question 3 being resolved first. |
| **7 — Signal aggregation** | Signal Aggregation Engine (§12), `ScoringProfile`, `ValidationReport` assembly. |
| **8 — AI explanation** | `AIExplanationProvider` (§13), Anthropic integration, `AIExplanation` persistence. |
| **9 — Frontend integration** | Swap mock services for real `apiClient` calls, one service at a time (§16), against a real deployed backend. Resolve the `PipelineStage` mismatch (Open Question 1) here at the latest — likely earlier, before Phase 4. |

---

## 18. Open Architectural Questions

## ARCHITECTURAL DECISIONS

Decisions made in this document, and why:

1. **Modular monolith, not microservices.** One FastAPI codebase + Celery workers of that same codebase. Nothing in the current scope justifies network boundaries between components yet (§3, §15).
2. **Celery + Redis for the job queue**, over lighter alternatives (arq/RQ), because the pipeline is a genuine sequential chain with per-stage retry needs — Celery's `chain` primitive and mature retry/backoff fit that shape directly (§2).
3. **Postgres as the single system of record**, with JSONB used narrowly (raw tool output, signal blobs) rather than going document-store-first — the domain is fundamentally relational (§2, §5).
4. **Frontend TypeScript types are the API contract.** The backend is designed to serialize into `src/types/*.ts` shapes exactly, not the reverse — this is what makes the existing mock-service seam (`apiClient`, already written) actually work (§16).
5. **`ValidationStage` is a normalized table, not JSONB-on-job** — trades a bit of write complexity for queryability and the audit trail the product principle requires (§5).
6. **`Finding` and "Recommendation" are the same table for MVP** — the curation/dedup layer implied by having both is real but premature; revisit when finding volume demands it (§5).
7. **`AIExplanation` is its own table with full prompt/response/model metadata**, not a text column — required for the auditability the brief explicitly asks for (§13).
8. **Sandbox execution and target-application security analysis are treated as two unrelated concerns** throughout — conflating them was identified as the biggest risk of under-specifying this document (§7).
9. **Zero engineering signals are AI-generated, enforced at the service layer** (AI's output fields are physically different fields from the signal fields, not just a convention) — this is the product's core differentiator and is treated as non-negotiable (§11, §13).
10. **Scoring weights live in a versioned, external config (`ScoringProfile`), never hardcoded**, so they can be calibrated later without a code change, and every report records which version scored it (§12).
11. **Polling (not SSE/WebSockets) for the MVP**, because the frontend already has a working polling mechanism and there is no evidence yet that it's insufficient (§4, §16).

## OPEN QUESTIONS — need your decision before implementation starts

1. **`PipelineStage` granularity mismatch.** The frontend's current union (9 stages, `scoring` covering both aggregation and confidence, no distinct `ai_explanation` stage, `completed` ordered before `report_generated`) does not match this phase's specified lifecycle (11 states, separate `SIGNAL_AGGREGATION`/`DEPLOYMENT_ASSESSMENT`/`AI_EXPLANATION`, `REPORT_GENERATED` before `COMPLETED`). My recommendation: expand the frontend's `PipelineStage` union and `PIPELINE_STAGES` config **additively** in Phase 9 (or earlier) to match the backend 1:1 — it's a non-breaking change (adding union members + config entries), but it does touch frontend files, so it needs your sign-off given "do not modify frontend" is standing guidance right now.
2. **Celery's operational overhead** vs. a lighter queue (`arq`) for a project this size, given it may be maintained by one person. I recommended Celery for its chaining/retry maturity; confirm that's worth the extra moving parts (Flower, broker tuning) versus starting simpler and migrating later.
3. **Sandbox isolation tier for MVP.** Hardened plain Docker (cheap, some residual kernel-escape risk) vs. paying for a managed isolated-execution provider (e.g. E2B) from day one (safer, has a bill attached, less infrastructure to operate). This is explicitly the highest-risk component in the system — I don't think this document should make this call unilaterally.
4. **`Finding`/`Recommendation` collapse** (Decision 6) — confirm this is acceptable for MVP, or if the two-tier model is wanted sooner than "when volume demands it."
5. **Scoring weight calibration.** The formula in §12 is illustrative, not evidence-based. Is there (or will there be) a labeled dataset of "this project was/wasn't actually production-ready" to calibrate against, or does this stay expert-asserted indefinitely?
6. **AI provider confirmation + budget.** Anthropic Claude assumed throughout (consistent with the rest of this project) — confirm, and confirm whether cost/rate constraints require caching or deduping explanation calls (e.g. skip re-explaining if findings are identical to the prior run).
7. **Auth strategy shape.** Email/password via `fastapi-users` as the MVP default, with GitHub OAuth as a later add-on — or should GitHub OAuth be first, given the Upload page already has "Import GitHub Repository" as a primary affordance?
8. **Object storage provider for MVP.** MinIO self-hosted (free, one more thing to operate) vs. a real cloud bucket from day one (small recurring cost, one less thing to operate) — affects the deploy target choice made in Phase 2.
9. **Polling vs. push, timing.** Confirmed fine to ship MVP on polling (Decision 11) — is there an appetite/timeline for SSE later, or is this permanently acceptable given the frontend already handles it gracefully?
10. **Real multi-tenancy scope for MVP.** Is this genuinely multi-user from day one, or effectively single-user (just you) for a while? This changes how much Phase 3 authorization work is load-bearing right now versus simplifiable short-term.
11. **One active job per project.** I assumed (in §6, `POST /validation` returns `409` if a job is already running) that only one `ValidationJob` can be in-flight per project at a time. Confirm — this affects whether the UI ever needs a "queue position" concept.
