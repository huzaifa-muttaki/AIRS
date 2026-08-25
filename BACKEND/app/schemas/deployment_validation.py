"""Mirrors `src/types/deploymentValidation.ts`. See
app/models/deployment_validation.py for why this is a sibling of
ValidationReportOut, not a redesign of it."""

from typing import Literal

from app.schemas.base import CamelModel

CheckStatus = Literal["pass", "fail", "not_applicable", "not_assessed"]
CheckCategory = Literal[
    "project_structure",
    "dependencies",
    "build",
    "tests",
    "application_startup",
    "health_smoke_test",
    "container_docker",
    "security",
    "configuration",
]
ComponentRole = Literal["frontend", "backend", "infrastructure", "library", "unknown"]
DeploymentReadinessVerdict = Literal["ready", "conditionally_ready", "not_ready", "insufficient_evidence"]


class ValidationCheckOut(CamelModel):
    check_id: str
    category: CheckCategory
    status: CheckStatus
    applicable: bool
    blocking: bool
    summary: str
    evidence: dict
    started_at: str
    completed_at: str
    duration_ms: int
    # None for project-wide checks (Docker/security/config) not scoped
    # to any one detected component.
    component_id: str | None
    component_role: ComponentRole | None
    component_language: str | None


class ValidationMatrixOut(CamelModel):
    job_id: str
    project_id: str
    verdict: DeploymentReadinessVerdict
    verdict_reason: str
    engine_version: str
    checks: list[ValidationCheckOut]
    created_at: str
