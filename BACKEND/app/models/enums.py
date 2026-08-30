"""
Shared enums for the SQLAlchemy models.

`PipelineStage` here is the *backend-authoritative* 11-stage lifecycle
defined in BACKEND_ARCHITECTURE.md §4. It is intentionally a superset of
the frontend's current `PipelineStage` union in `src/types/validation.ts`
(9 stages, no distinct AI_EXPLANATION/DEPLOYMENT_ASSESSMENT stage). That
mismatch is documented as Open Question 1 in BACKEND_ARCHITECTURE.md and
is NOT reconciled by this phase — Phase 2 does not implement the pipeline
itself, only the persistence shape it will eventually write to.
"""

import enum


class PipelineStage(str, enum.Enum):
    CREATED = "created"
    QUEUED = "queued"
    STATIC_ANALYSIS = "static_analysis"
    DEPENDENCY_VALIDATION = "dependency_validation"
    SANDBOX_EXECUTION = "sandbox_execution"
    RUNTIME_ANALYSIS = "runtime_analysis"
    SIGNAL_AGGREGATION = "signal_aggregation"
    DEPLOYMENT_ASSESSMENT = "deployment_assessment"
    AI_EXPLANATION = "ai_explanation"
    REPORT_GENERATED = "report_generated"
    COMPLETED = "completed"


class JobStatus(str, enum.Enum):
    """Coarse overall job status — distinct from `current_stage`."""

    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class JobOutcome(str, enum.Enum):
    PASSED = "passed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Severity(str, enum.Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class FindingCategory(str, enum.Enum):
    SECURITY = "security"
    ARCHITECTURE = "architecture"
    MAINTAINABILITY = "maintainability"
    DEPENDENCY = "dependency"
    RUNTIME = "runtime"
    # Added for multi-language static analysis (ESLint / tsc / and, later,
    # Checkstyle / SpotBugs). STYLE = stylistic / lint-convention issues;
    # CORRECTNESS = type errors and provable bug patterns (tsc, javac,
    # eslint no-undef-class rules). Both are treated as quality/evidence
    # signals — neither is a deployment blocker on its own.
    STYLE = "style"
    CORRECTNESS = "correctness"


class Effort(str, enum.Enum):
    SMALL = "Small"
    MEDIUM = "Medium"
    LARGE = "Large"


class RiskLevel(str, enum.Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


class ValidationVerdict(str, enum.Enum):
    PRODUCTION_READY = "Production Ready"
    READY_FOR_STAGING = "Ready for Staging"
    NEEDS_IMPROVEMENT = "Needs Improvement"
    NOT_READY = "Not Ready"
    # A report exists, but too little real evidence was gathered to judge
    # it at all — distinct from `None` ("no report yet"). See
    # apply_gates()'s minimum_coverage_ratio gate in
    # app/analysis/signals/aggregator.py.
    INSUFFICIENT_EVIDENCE = "Insufficient Evidence"


class ProjectSource(str, enum.Enum):
    ZIP = "zip"
    GITHUB = "github"


class AIExplanationStatus(str, enum.Enum):
    OK = "ok"
    ERROR = "error"
    TIMEOUT = "timeout"


class ProjectType(str, enum.Enum):
    """Project Understanding layer (see app/analysis/profile/detector.py)
    — deliberately conservative, matches the categories the detector can
    actually justify with file/content evidence. UNKNOWN is a legitimate,
    expected outcome, not an error state."""

    WEB_APPLICATION = "web_application"
    WEB_API = "web_api"
    CLI_APPLICATION = "cli_application"
    BACKGROUND_WORKER = "background_worker"
    LIBRARY_PACKAGE = "library_package"
    CONTAINERIZED_SERVICE = "containerized_service"
    # 2+ meaningfully distinct components detected (see ProjectComponent) —
    # e.g. a React frontend alongside a FastAPI backend. The project-level
    # rollup can no longer be honestly described by one of the types
    # above; per-component project_type still applies to each component.
    FULL_STACK = "full_stack"
    UNKNOWN = "unknown"


class ComponentRole(str, enum.Enum):
    """What part of the overall project a ProjectComponent plays —
    independent of its language/framework. A project with exactly one
    component still gets one of these (usually UNKNOWN, unless its
    project_type is confidently backend/frontend-shaped)."""

    FRONTEND = "frontend"
    BACKEND = "backend"
    INFRASTRUCTURE = "infrastructure"
    LIBRARY = "library"
    UNKNOWN = "unknown"


class DetectionConfidence(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class CheckStatus(str, enum.Enum):
    """The 4 semantically distinct outcomes of a Deployment Validation
    Engine check (Phase 2) — see app/analysis/deployment/. PASS/FAIL
    require AIRS to have actually executed the check; NOT_APPLICABLE
    and NOT_ASSESSED are both "didn't run", but for opposite reasons
    (doesn't apply to this project vs. AIRS couldn't legitimately
    assess it) and must never be conflated with PASS."""

    PASS = "pass"
    FAIL = "fail"
    NOT_APPLICABLE = "not_applicable"
    NOT_ASSESSED = "not_assessed"


class CheckCategory(str, enum.Enum):
    PROJECT_STRUCTURE = "project_structure"
    DEPENDENCIES = "dependencies"
    BUILD = "build"
    TESTS = "tests"
    APPLICATION_STARTUP = "application_startup"
    HEALTH_SMOKE_TEST = "health_smoke_test"
    CONTAINER_DOCKER = "container_docker"
    SECURITY = "security"
    CONFIGURATION = "configuration"


class DeploymentReadinessVerdict(str, enum.Enum):
    """The Deployment Validation Engine's output — deliberately distinct
    from ValidationVerdict (Phase 9's weighted-average score verdict).
    Evidence-based, not a percentage: see
    app/analysis/deployment/evaluator.py."""

    READY = "ready"
    CONDITIONALLY_READY = "conditionally_ready"
    NOT_READY = "not_ready"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
