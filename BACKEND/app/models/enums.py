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
