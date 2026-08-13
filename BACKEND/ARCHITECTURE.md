# AIRS Backend — Implementation-Level Architecture (Phase 2 + 4 + 5 + 6 + 7 + 8)

This document explains the code in `BACKEND/` as it actually exists
today. For the full system design (including everything not built yet),
see `/BACKEND_ARCHITECTURE.md` at the repo root — this file is its
implementation notes, not a replacement for it. Phase 2 (models, schemas,
routers, Celery/Redis wiring), Phase 4 (the validation pipeline
skeleton), Phase 5 (real Static Analysis + Dependency Validation),
Phase 6 (real Sandbox Execution + Runtime Monitoring), Phase 7 (real
Signal Aggregation + Deployment Assessment), and Phase 8 (real AI
Explanation — see below) are all reflected here; Phase 3 (auth +
projects) was folded into Phase 2's build.

## Layering

```
app/api/*.py        FastAPI routers — parse request, call a service, return a schema.
                     No SQLAlchemy, no business logic here.
        │
app/services/*.py    The actual logic. Framework-agnostic (no FastAPI imports).
                     Takes a `Session` and plain arguments, returns ORM
                     model instances or raises a domain-specific
                     exception (e.g. `ProjectNotFoundError`) — routers
                     translate those exceptions into HTTP status codes.
        │
app/schemas/mappers.py   ORM model -> Pydantic schema conversion. Kept
                     separate from both models and schemas so neither
                     needs to know about the other.
        │
app/models/*.py      SQLAlchemy 2.0 ORM models — the persistence shape.
        │
app/db/*.py           Engine/session construction.
```

`app/core/` holds cross-cutting things that don't belong to one layer:
`config.py` (settings), `security.py` (password hashing + JWT, no
FastAPI dependency), `token_blocklist.py` (logout/revocation).

`app/worker/` is a second entry point into the *same* codebase — see
"Modular monolith" below.

## Why services return ORM models, not schemas

Every `*_service.py` method returns SQLAlchemy model instances (or
raises), never a Pydantic schema. Routers call `app/schemas/mappers.py`
to convert right before returning. This keeps the service layer
reusable from the Celery worker side later (a pipeline task calling
`ValidationJobService` shouldn't have to think about API response
shapes) — see BACKEND_ARCHITECTURE.md §3's module responsibility table,
which explicitly expects services to be called from both the API
process and worker tasks.

## Modular monolith, concretely

`app/main.py` (FastAPI, `uvicorn` entrypoint) and `app/worker/celery_app.py`
(Celery, `celery worker` entrypoint) import from the **same** `app/`
package — same models, same services, same DB session pattern. There is
no network boundary between them; "the worker" is just a different
process running the same code with a different entrypoint. This is the
"modular monolith" decision from BACKEND_ARCHITECTURE.md §3/§15, made
concrete.

## Why UUIDs are `String(36)`, not native Postgres `UUID`

Every model uses `String(36)` primary keys (`app/models/mixins.py`)
rather than SQLAlchemy's Postgres-native `UUID` type. This is a
deliberate portability choice: it lets the exact same model definitions
run against both PostgreSQL (production) and SQLite (the test suite, in
the absence of a local Postgres instance — see `BACKEND/README.md`)
without a dialect-specific type. The cost is a few bytes of storage and
losing Postgres's native UUID indexing — acceptable for Phase 2; worth
revisiting if UUID column performance ever actually matters.

## Why some foreign keys aren't real foreign keys

`Project.latest_job_id`, `Project.latest_report_id`, and
`ValidationJob.report_id` are plain `String(36)` columns, not
`ForeignKey(...)`-constrained ones. `projects` and `validation_jobs`
reference each other in both directions (a project points at its latest
job; a job points back at its project) — a true circular `ForeignKey`
pair breaks `Base.metadata.create_all()`'s table-creation ordering
(and SQLite can't `ALTER TABLE ADD CONSTRAINT` to work around it the way
Postgres can). The **enforced** direction is `ValidationJob.project_id
-> projects.id` and `ValidationReport.job_id -> validation_jobs.id`;
the reverse "latest pointer" columns are kept correct by
`ProjectService.update_latest_run()`, called transactionally wherever a
job/report changes — see the comments on those columns in
`app/models/project.py` and `app/models/validation_job.py`.

## Why camelCase JSON

Every schema extends `CamelModel` (`app/schemas/base.py`), which
generates camelCase aliases (`created_at` -> `createdAt`) so wire JSON
matches the frontend's `src/types/*.ts` interfaces field-for-field,
verified against the actual frontend source, not guessed. FastAPI's
`response_model_by_alias=True` default means routes need zero extra
config for this.

## The `PipelineStage` mismatch (Open Question 1)

`app/models/enums.py`'s `PipelineStage` has 11 values, matching the
lifecycle this phase's brief specified (`CREATED` … `COMPLETED`,
including distinct `SIGNAL_AGGREGATION`/`DEPLOYMENT_ASSESSMENT`/
`AI_EXPLANATION` stages). The frontend's `PipelineStage` union in
`src/types/validation.ts` has 9 values and doesn't distinguish those
three. This is `BACKEND_ARCHITECTURE.md` Open Question 1, and it is
**not resolved in Phase 2** — the API schemas (`app/schemas/project.py`,
`app/schemas/validation.py`) deliberately type stage fields as plain
`str` rather than a strict `Literal` of either union, specifically so
this phase doesn't have to force a decision that touches frontend files.

## What's implemented and what's still stubbed

Real, working, tested:
- User registration/login/JWT/refresh/logout (with Redis-backed
  revocation, gracefully falling back to an in-process store if Redis
  is unreachable — see `app/core/token_blocklist.py`).
- Project creation (zip upload to local disk, or a GitHub source
  reference), listing, ownership-scoped retrieval.
- ValidationJob creation — creates the job row and all 9 tracked
  `ValidationStage` rows (`QUEUED` marked `in_progress`, the rest
  `pending`), enforces one active job per project, supports
  cancellation.
- **The pipeline runs end to end (Phase 4)** — `POST /projects/{id}/validation`
  dispatches a real Celery task (`run_pipeline`, `app/worker/tasks.py`)
  immediately after creating the job, storing its id on
  `ValidationJob.pipeline_task_id`. That task builds an 8-step Celery
  `chain`, one task per stage from `STATIC_ANALYSIS` through
  `REPORT_GENERATED`. The last task creates the job's one
  `ValidationReport` row and marks the job `COMPLETED`.
- **`STATIC_ANALYSIS` and `DEPENDENCY_VALIDATION` do real work (Phase 5).**
  `app/analysis/static/orchestrator.py` extracts the uploaded zip
  (`app/analysis/extraction.py`, with zip-slip/zip-bomb guards enforced
  during extraction) into a scratch temp dir and runs Pylint, Bandit, and
  Radon against it as subprocesses, persisting one `AnalysisResult` row
  per tool plus a normalized `Finding` row per issue.
  `app/analysis/dependencies/aggregator.py` parses `requirements.txt`
  (exact `package==version` pins only) and queries OSV.dev's free batch
  API for known vulnerabilities, with an in-task retry loop (not
  Celery's `autoretry_for` — see the comment on `_call_with_retries` in
  `tasks.py` for why) for transient network failures. Both stages
  tolerate a GitHub-sourced project gracefully (`storage_key=""`, still
  true — nothing clones a repo yet): they complete with an honest
  "nothing to scan" detail instead of erroring. A single broken static
  analysis tool (missing binary, crash) doesn't take the other two down
  or fail the stage — see `StaticAnalysisOrchestrator.run()`.
  `generate_report_task` reads the persisted `AnalysisResult.raw_output`
  and `Finding` rows back into `ValidationReport.static_analysis_summary`/
  `dependency_summary` — real counts, not stubs, for the first time.
- **`SANDBOX_EXECUTION` and `RUNTIME_ANALYSIS` do real work (Phase 6).**
  `app/analysis/sandbox/builder.py` looks for a `Dockerfile` at the
  extracted project root and builds it via the Docker SDK (outbound
  network allowed during build only — see the module docstring for why
  a literal reading of §7's "same constraints" would break `pip
  install`); `runner.py` starts the built image as a heavily constrained
  container (memory/CPU/pids limits, read-only rootfs, non-root,
  `cap_drop=["ALL"]`, zero AIRS secrets, an isolated `internal: true`
  network with only a loopback-published port reachable from the
  worker) and health-checks it, **leaving it running** on success.
  `app/analysis/runtime/load_test.py` then runs k6 against that exact
  container (re-found via the `AnalysisResult` row `sandbox_execution_task`
  persisted, not a Celery chain return value — same pattern
  `generate_report_task` already used for the static/dependency
  summaries) while `resource_sampler.py` concurrently polls the Docker
  SDK's stats API, before `runtime_analysis_task` tears the container
  down in its own `finally`. `ValidationJob.active_container_id` (new
  column) is set the instant a container starts — not after the
  health-check wait — specifically so cancellation (see below) can find
  and stop it even mid-startup. A non-zero exit or unexpected
  termination becomes a `Finding(category=RUNTIME, severity=CRITICAL)`.
  A project without a `Dockerfile` (or with only a `docker-compose.yml`
  — MVP is single-container builds only) completes with an honest skip,
  same pattern as Phase 5's "nothing to scan." k6 not being installed is
  likewise an honest skip, never a fabricated result.
  **`SIGNAL_AGGREGATION` and `DEPLOYMENT_ASSESSMENT` do real work (Phase 7).**
  `app/analysis/signals/aggregator.py`'s `SignalAggregator.compute()`
  reads back the `Finding`/`AnalysisResult` rows Phases 5-6 already
  persisted and computes 9 of the 11 `EngineeringSignals` (everything
  except `deploymentConfidence`/`validationStatus`) via a versioned,
  externalized `ScoringProfile`
  (`app/analysis/signals/scoring_profile_v1.yaml` — weights, severity
  penalties, hard gates, thresholds; nothing scoring-related is
  hardcoded in Python, per BACKEND_ARCHITECTURE.md §12). A signal is
  `None` only when the stage that would produce it never ran at all —
  a stage that ran and found nothing earns a real 100, not "unmeasured."
  `deployment_confidence` is a weighted average over whichever of the 5
  formula inputs are actually present, with weights renormalized to sum
  to 1 among those — not zero-filling missing inputs and not silently
  claiming a full computation happened. `apply_gates()`
  (`deployment_assessment_task`) then applies §12's exact hard gates
  (any critical finding caps confidence at `critical_findings_cap`;
  `runtime_stability` below a threshold caps it separately) and derives
  `validation_status` from the configured thresholds — split into two
  tasks/stages to match the pipeline's own `SIGNAL_AGGREGATION` →
  `DEPLOYMENT_ASSESSMENT` sequence. §12 specifies exact math only for
  `deployment_confidence`/`validation_status`; the other 7 signals
  (`securityScore`, `architectureHealth`, `maintainability`,
  `dependencyHealth`, `runtimeStability`, `resourceEfficiency`,
  `technicalDebtScore`) are specified only by data source in the
  architecture doc — this phase's concrete formulas for those are
  documented inline in `aggregator.py` and in the approved Phase 7 plan.
  `generate_report_task` reads both stages' persisted output back
  (`_build_signals`) and also computes `score_delta_since_last_run`
  against the project's previous `ValidationReport`, if any
  (`_build_score_delta`) — `0` when there's no prior report or either
  side wasn't measured, distinct from `deployment_confidence` itself
  where `None` is the honest value for "never measured."
  **`AI_EXPLANATION` does real work (Phase 8).** `app/analysis/ai/`
  holds the provider boundary: `explanation_provider.py`'s
  `AIExplanationProvider` protocol (plus `ExplanationInput`/
  `ExplanationOutput`/`get_ai_explanation_provider()`) is all
  `app/worker/tasks.py` depends on — `anthropic_provider.py`'s
  `AnthropicExplanationProvider` is the only file that imports
  `anthropic`, so swapping providers later means writing one new class
  and changing the factory. `ai_explanation_task` builds a structured
  input from the signals/findings/stage-summaries Phases 5-7 already
  computed (findings capped at `ai_explanation_max_findings`, ranked
  by severity — token-cost control only, never a scoring input) and
  asks Claude to *explain* that already-computed result, never to
  recalculate or override it (BACKEND_ARCHITECTURE.md §13; §11's
  product principle that none of the 11 signals are AI-generated still
  holds). A provider failure — missing `ANTHROPIC_API_KEY`, timeout,
  rate limit, malformed/empty response — is caught inside the task and
  recorded as `status=error`/`timeout` with a deterministic fallback
  string; it never fails the stage or the job. Like every other real
  stage, the result is first persisted via `AnalysisResult` (`tool_name="anthropic"`)
  rather than directly as an `AIExplanation` row: `AIExplanation.report_id`
  is a NOT NULL FK to a `ValidationReport` that doesn't exist yet at
  this point in the chain. `generate_report_task` is the one place
  that reads it back and constructs the real `AIExplanation` row, right
  after the report itself is flushed and has an `id`. `cloud_cost_risk`
  and `lines_analyzed` remain hardcoded (`RiskLevel.LOW` / `0`) —
  neither is assigned to any phase by the architecture doc, and
  computing them for real was explicitly scoped out rather than
  silently attempted.
- Cancellation now also calls `celery_app.control.revoke(...)` on the
  stored task id, in addition to the DB-row updates it already did, and
  — since Phase 6 — dispatches `force_stop_container_task` if
  `ValidationJob.active_container_id` is set, so a live sandbox
  container gets force-stopped immediately rather than sitting there
  until the next janitor sweep. `revoke()` itself is still best-effort:
  it reliably stops the pipeline before a task starts, but can't
  forcibly interrupt a task already mid-work. What actually guarantees a
  cancelled job stops advancing is that every task re-checks
  `job.status == RUNNING` before doing anything, and no-ops if the job
  was already cancelled/failed concurrently — that DB-state check is the
  real safety net, not the revoke call, for everything except an
  already-running container (which needs the explicit force-stop
  dispatch, since neither revoke nor the status check can reach into
  Docker).
- A Celery Beat schedule (`janitor_sweep_task`, `app/worker/celery_app.py`)
  force-removes any sandbox-network container older than
  `janitor_max_container_age_minutes` — the safety net under both the
  normal `finally`-block cleanup and the cancellation force-stop path,
  per BACKEND_ARCHITECTURE.md §7.
- Report/dashboard **read** endpoints — a job that completes now
  produces a real, fetchable `ValidationReport` with genuinely-computed
  `EngineeringSignals` (Phase 7) wherever the underlying stage actually
  ran, and a real `aiExplanation` (Phase 8) — the latest `AIExplanation`
  row's `output_text`, populated whether the AI call succeeded or not
  (a failure still produces a fallback string, never `null`). Every
  other field stays `null` only for what was never measured, never
  fabricated.

Deliberately not implemented (later phases, per
`BACKEND_ARCHITECTURE.md` §17):
- Per-attempt `AIExplanation` metadata (model, prompt version, latency,
  every retry) isn't exposed via the API — only the flattened latest
  `output_text` is (`ValidationReportOut.aiExplanation`), matching what
  the frontend already consumes. The full audit trail exists in the
  `ai_explanations` table for anyone querying the DB directly; adding a
  dedicated endpoint/schema for it was out of scope for Phase 8.
- `prioritized_findings` (part of §13's AI output contract) is captured
  in the `AnalysisResult` audit trail for the `AI_EXPLANATION` stage but
  has no dedicated column on `AIExplanation` or field in the API — no
  existing schema or frontend consumer needed it yet.
- True historical trending for `technicalDebtScore` ("finding density
  **over time**" per §12) isn't built — there's no second report to
  trend against on a project's first run; Phase 7's version is a
  current-report-only rollup, not a full implementation of that phrase.
- `cloud_cost_risk` computation and real `lines_analyzed` counting —
  neither is assigned to any phase by the architecture doc; both stay
  at their honest placeholder values (`RiskLevel.LOW` / `0`) rather than
  a silently-invented heuristic.
- No general Celery-level timeout/retry policy — Phase 5 added a
  narrow, task-local retry loop for OSV only; Phase 6 added the
  `sandbox` queue route (bounded concurrency, §7) but no per-task
  `time_limit`/`soft_time_limit` yet — `sandbox_max_wall_clock_seconds`
  exists as a setting but is currently only enforced via
  `container.stop()` inside `runner.py`/`load_test.py`'s own subprocess
  timeouts, not as a Celery task-level hard limit.
- Sandbox isolation is plain Docker, not gVisor/Firecracker/a managed
  provider — explicitly the accepted MVP residual risk per §7 and Open
  Question 3, unchanged by this phase.
- The architecture doc's `link_error` chain-callback design was
  considered and deliberately **not** added: Celery's chain already
  stops calling the next stage once one task raises (that's the default
  success-link semantics, not something `link_error` is needed for), and
  each task's own `except` block already marks the job `FAILED` before
  re-raising.
- Language/framework auto-detection doesn't exist — `Project.language`
  is always `""`. Static analysis unconditionally runs the Python
  adapter set (the only language the product advertises in
  `SUPPORTED_TECH`); real multi-language dispatch is deferred to
  whenever JS/TS support is prioritized.
- Dependency validation only parses `requirements.txt` exact pins
  (`package==version`); ranges, extras, `pyproject.toml`, and
  `Pipfile.lock` are not parsed. Only OSV is queried — no severity
  scoring beyond "known vulnerability = HIGH" (real CVSS-vector parsing
  isn't done), and `outdated`/`unmaintained` in `DependencySummary` are
  always `0` — OSV doesn't report either, and nothing else computes them.
- Object storage is local disk, not S3/MinIO (`app/services/storage.py`
  is written as a swappable interface for exactly this reason).
- GitHub source projects record the repo URL only — nothing clones it,
  so a GitHub-sourced job's `STATIC_ANALYSIS`/`DEPENDENCY_VALIDATION`
  stages complete with an honest "nothing to scan" detail and a `null`
  summary rather than a fabricated result.

## Testing approach

`tests/conftest.py` runs the whole API against an in-memory SQLite
database via FastAPI's dependency override mechanism
(`app.dependency_overrides[get_db]`), with a fresh schema per test
function. This proves the ORM/service/API layers are wired correctly
without needing Docker or a network connection — deliberately, since
this development environment had neither a local PostgreSQL nor Redis
instance available. It does not prove Postgres-specific behavior (e.g.
native `ENUM` type creation, `JSONB` vs `JSON`) — see
`BACKEND/README.md` for how to verify against real Postgres before
deploying.
