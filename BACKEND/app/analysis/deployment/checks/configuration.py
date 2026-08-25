"""
I1 — REQUIRED_ENVIRONMENT. Deliberately conservative per the approved
product decision: AIRS has no real target deployment environment to
validate required configuration values against, and Phase 1 only
detects the *presence* of a `.env.example`-style file, never which
named variables are actually required. Presence of that file must
NOT be read as "configuration is valid" — this check is always
NOT_ASSESSED, non-blocking, informational. Never exposes any variable
value, only the boolean detection state Phase 1 already recorded.
"""

from datetime import datetime, timezone

from app.analysis.deployment.contracts import CheckResult, PlannedCheck
from app.models.enums import CheckStatus
from app.models.project_profile import ProjectProfile


def run(plan: PlannedCheck, profile: ProjectProfile) -> CheckResult:
    now = datetime.now(timezone.utc)
    if profile.environment_variables_detected:
        summary = (
            "Environment configuration appears to be documented (e.g. a .env.example-style file was found), "
            "but AIRS cannot verify which values are actually required in production."
        )
    else:
        summary = (
            "No environment configuration documentation was detected, and AIRS cannot determine whether "
            "production configuration is required or already satisfied."
        )

    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=CheckStatus.NOT_ASSESSED,
        applicable=True,
        blocking=False,
        summary=summary,
        evidence={"configurationDocumented": profile.environment_variables_detected},
        started_at=now,
        completed_at=now,
        duration_ms=0,
    )
