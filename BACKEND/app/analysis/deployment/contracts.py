"""
Shared dataclasses for the Deployment Validation Engine (Phase 2). The
Validation Plan Generator, Check Executors, and Deployment Readiness
Evaluator all speak this shape — kept separate from the persisted
SQLAlchemy models (app/models/deployment_validation.py) the same way
app/analysis/profile/detector.py's ProjectProfileResult is separate
from ProjectProfile: computation is pure and independently testable
without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.models.enums import CheckCategory, CheckStatus, ComponentRole
from app.models.project_component import ProjectComponent

DEPLOYMENT_VALIDATION_ENGINE_VERSION = "v2"


def component_root_path(component: ProjectComponent, project_path: Path) -> Path:
    """Where this component's own files live inside the extracted tree
    — "" (root_path) means the project root itself. Commands built by
    LanguageAdapter (relative filenames like "requirements.txt") are
    only correct when CommandWorkspace archives exactly this
    subdirectory, not the whole upload."""
    return project_path / component.root_path if component.root_path else project_path


@dataclass
class PlannedCheck:
    """One row of the Validation Plan — what the plan generator decided
    about a check before any executor runs, and why. A single-component
    project produces the same 12 checks (A1/B1/B2/C1/D1/D2/E1/F1/G1/G2/
    H1/I1) it always has; a multi-component project produces that same
    set once per component (tagged via component_id/component_role/
    component_language), plus the project-wide checks (G1/G2/H1/I1)
    exactly once regardless of component count."""

    check_id: str
    category: CheckCategory
    applicable: bool
    reason: str
    # Only meaningful when `applicable` is True — would a FAIL on this
    # specific check block deployment readiness? See
    # app/analysis/deployment/policy.py. Security is the one check whose
    # blocking-ness also depends on runtime evidence (severity found),
    # not just the check_id — its executor overrides this.
    blocking: bool
    # An advisory check is real evidence worth showing, but its status
    # (including a FAIL or a NOT_ASSESSED) must NEVER downgrade the
    # deployment verdict — see app/analysis/deployment/evaluator.py.
    # Used for things that are good practice / worth a nudge but are not
    # themselves a deployment gap (e.g. "this project documents its
    # environment variables — make sure prod config is supplied at
    # deploy time"). Advisory always implies non-blocking.
    advisory: bool = False
    # None for project-wide checks (Docker, security, environment
    # config) — these aren't scoped to any one component.
    component_id: str | None = None
    component_role: ComponentRole | None = None
    component_language: str | None = None


@dataclass
class CheckResult:
    check_id: str
    category: CheckCategory
    status: CheckStatus
    applicable: bool
    blocking: bool
    summary: str
    evidence: dict
    started_at: datetime
    completed_at: datetime
    duration_ms: int
    advisory: bool = False
    component_id: str | None = None
    component_role: ComponentRole | None = None
    component_language: str | None = None


def not_applicable_result(plan: PlannedCheck, reason: str) -> CheckResult:
    now = datetime.now(timezone.utc)
    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=CheckStatus.NOT_APPLICABLE,
        applicable=False,
        blocking=False,
        summary=reason,
        evidence={"reason": reason},
        started_at=now,
        completed_at=now,
        duration_ms=0,
        advisory=plan.advisory,
        component_id=plan.component_id,
        component_role=plan.component_role,
        component_language=plan.component_language,
    )


def not_assessed_result(plan: PlannedCheck, reason: str, *, advisory: bool | None = None) -> CheckResult:
    """`advisory` overrides the plan's flag for this one result — used
    when a check is normally verdict-affecting but this particular
    "couldn't assess" outcome is an AIRS coverage limitation, not a
    project gap (e.g. security.static with no analyzer for the stack)."""
    now = datetime.now(timezone.utc)
    is_advisory = plan.advisory if advisory is None else advisory
    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=CheckStatus.NOT_ASSESSED,
        applicable=plan.applicable,
        blocking=plan.blocking and not is_advisory,
        summary=reason,
        evidence={"reason": reason},
        started_at=now,
        completed_at=now,
        duration_ms=0,
        advisory=is_advisory,
        component_id=plan.component_id,
        component_role=plan.component_role,
        component_language=plan.component_language,
    )


def build_result(
    plan: PlannedCheck, status: CheckStatus, summary: str, evidence: dict, started_at: datetime
) -> CheckResult:
    """Shared timing/boilerplate for an executor that actually ran
    something (as opposed to not_applicable_result/not_assessed_result,
    which are always instantaneous)."""
    completed_at = datetime.now(timezone.utc)
    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=status,
        applicable=plan.applicable,
        blocking=plan.blocking,
        summary=summary,
        evidence=evidence,
        advisory=plan.advisory,
        component_id=plan.component_id,
        component_role=plan.component_role,
        component_language=plan.component_language,
        started_at=started_at,
        completed_at=completed_at,
        duration_ms=int((completed_at - started_at).total_seconds() * 1000),
    )


def truncate_text(text: str | None, limit: int = 4000) -> str:
    """Bounded evidence, never unlimited raw stdout/stderr in the
    persisted matrix — per Phase 2's evidence-model requirement."""
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more characters]"
