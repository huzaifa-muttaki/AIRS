"""
Mirrors `src/types/project.ts` exactly, field for field.

`latestJobStage` is typed `str | None` rather than a strict Literal of
the frontend's 9-value `PipelineStage` union: the backend's internal
pipeline (app/models/enums.py) has 11 stages per
BACKEND_ARCHITECTURE.md §4, and reconciling the two is Open Question 1
in that document — deliberately not resolved in Phase 2. Forcing a
Literal here would raise validation errors the moment a real pipeline
(a later phase) reaches a stage the frontend doesn't know about yet.
"""

from typing import Literal

from app.schemas.base import CamelModel
from app.schemas.common import RiskLevel, ValidationVerdict


class ProjectOut(CamelModel):
    id: str
    name: str
    description: str
    repository: str
    language: str
    framework: str
    tech_stack: list[str]
    lines_of_code: int
    created_at: str

    latest_job_id: str | None
    latest_job_stage: str | None
    latest_report_id: str | None

    deployment_confidence: int | None
    latest_validation_status: ValidationVerdict | None
    cloud_cost_risk: RiskLevel | None
    last_validated_at: str | None


class UploadProjectRequest(CamelModel):
    """Backs the JSON branch of `POST /projects` (source="github"). The
    zip-upload branch is multipart/form-data, handled separately in the
    router — see BACKEND_ARCHITECTURE.md §6."""

    name: str
    source: Literal["zip", "github"]
    source_ref: str
