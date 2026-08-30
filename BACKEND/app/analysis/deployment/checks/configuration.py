"""
I1 — REQUIRED_ENVIRONMENT. Deliberately conservative per the approved
product decision: AIRS has no real target deployment environment to
validate required configuration values against, and Phase 1 only
detects the *presence* of a `.env.example`-style file, never which
named variables are actually required. Presence of that file must
NOT be read as "configuration is valid". Never exposes any variable
value, only the boolean detection state Phase 1 already recorded.

This check is ADVISORY (see app/analysis/deployment/contracts.py): its
state is real, useful evidence but never downgrades the verdict — a
documented environment file is good practice, not a deployment gap.

Two outcomes:
  * A `.env.example`/.env WAS found -> NOT_ASSESSED (advisory): there is
    a real production-config surface AIRS can't verify — surfaced as a
    "make sure prod config is supplied at deploy time" nudge, which the
    evaluator ignores when deciding READY/NOT_READY.
  * Nothing found -> NOT_APPLICABLE.
"""

from datetime import datetime, timezone
from pathlib import Path

from app.analysis.deployment.env_analysis import analyze_environment
from app.analysis.deployment.contracts import CheckResult, PlannedCheck
from app.models.enums import CheckStatus
from app.models.project_profile import ProjectProfile


def run(plan: PlannedCheck, profile: ProjectProfile, project_path: Path | None = None) -> CheckResult:
    now = datetime.now(timezone.utc)

    # M3-F: cross-reference declared (.env.example) vs. referenced (source)
    # variable NAMES — never values. Falls back to the profile boolean
    # when no path is available (legacy callers / tests).
    ev = analyze_environment(project_path) if project_path is not None else None
    documented = ev.example_present if ev is not None else profile.environment_variables_detected

    evidence: dict = {"configurationDocumented": documented}
    if ev is not None:
        evidence.update(
            {
                "exampleFile": ev.example_file,
                "documentedAndReferenced": ev.documented,
                "declaredNotReferenced": ev.declared_only,
                "referencedNotDocumented": ev.referenced_undocumented,
                "counts": ev.counts,
            }
        )

    if documented or (ev is not None and ev.referenced_undocumented):
        status = CheckStatus.NOT_ASSESSED
        applicable = True
        parts = []
        if ev is not None and ev.documented:
            parts.append(f"{len(ev.documented)} variable(s) are documented and referenced in source")
        if ev is not None and ev.referenced_undocumented:
            parts.append(
                f"{len(ev.referenced_undocumented)} referenced in source but not in "
                f"{ev.example_file or '.env.example'} ({', '.join(ev.referenced_undocumented[:8])})"
            )
        if ev is not None and ev.declared_only:
            parts.append(f"{len(ev.declared_only)} declared but not seen referenced in source")
        detail = "; ".join(parts) if parts else "a .env.example-style file was found"
        summary = (
            f"Advisory: {detail}. AIRS can't verify which values are actually required in production — make "
            "sure they are supplied at deploy time. This does not affect the deployment verdict."
        )
    else:
        status = CheckStatus.NOT_APPLICABLE
        applicable = False
        summary = (
            "No environment configuration documentation was detected, and no environment-variable references "
            "were found in source — nothing for AIRS to check here. If this service needs production "
            "configuration, make sure it's provided at deploy time."
        )

    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=status,
        applicable=applicable,
        blocking=False,
        advisory=plan.advisory,
        summary=summary,
        evidence=evidence,
        started_at=now,
        completed_at=now,
        duration_ms=0,
    )
