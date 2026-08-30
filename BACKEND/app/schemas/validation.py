"""Mirrors `src/types/validation.ts`. `stage`/`status`/`currentStage`/
`outcome` are `str` rather than strict Literals for the same reason
documented in schemas/project.py — see Open Question 1 in
BACKEND_ARCHITECTURE.md."""

from app.schemas.base import CamelModel


class StageEventOut(CamelModel):
    stage: str
    status: str  # pending | in_progress | completed | failed
    started_at: str | None = None
    completed_at: str | None = None
    detail: str | None = None
    # The failure reason for a `failed` stage — surfaced so the progress
    # UI can tell the developer *what* went wrong, not just *that* it did.
    error: str | None = None


class ValidationJobOut(CamelModel):
    id: str
    project_id: str
    project_name: str
    current_stage: str
    outcome: str | None
    stages: list[StageEventOut]
    started_at: str | None
    completed_at: str | None
    report_id: str | None
