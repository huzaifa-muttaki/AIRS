"""
H1 — STATIC_SECURITY: reuses the existing static security analysis
(app/analysis/static/bandit_adapter.py via the existing pipeline's
static_analysis_task) — no re-scan, no duplicate engine. Reads the
already-persisted Finding rows for this job.

Blocking policy (approved for this phase): a CRITICAL security finding
blocks deployment readiness. A HIGH finding is real evidence surfaced
as a FAIL (not silently absorbed into a clean-looking PASS) but is
non-blocking on its own — this executor computes `blocking` dynamically
per the severity actually found, which is why "security.static" is
deliberately absent from app/analysis/deployment/policy.py's static
table. MEDIUM/LOW findings are informational only and never cause FAIL.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.analysis.deployment.contracts import CheckResult, PlannedCheck, build_result, not_assessed_result
from app.models.enums import CheckStatus, FindingCategory, PipelineStage, Severity
from app.models.analysis_result import AnalysisResult
from app.models.finding import Finding


def run(plan: PlannedCheck, db: Session, job_id: str) -> CheckResult:
    static_ran = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS)
        .first()
        is not None
    )
    if not static_ran:
        return not_assessed_result(plan, "Static analysis has not run for this job yet.")

    started = datetime.now(timezone.utc)
    findings = (
        db.query(Finding)
        .filter(Finding.job_id == job_id, Finding.category == FindingCategory.SECURITY)
        .all()
    )
    counts = {sev: 0 for sev in Severity}
    for f in findings:
        counts[f.severity] += 1

    critical = counts[Severity.CRITICAL]
    high = counts[Severity.HIGH]

    if critical > 0:
        status, blocking = CheckStatus.FAIL, True
        summary = f"{critical} critical security finding(s) — blocks deployment readiness."
    elif high > 0:
        status, blocking = CheckStatus.FAIL, False
        summary = f"{high} high-severity security finding(s) — a real gap, does not block readiness on its own."
    else:
        status, blocking = CheckStatus.PASS, False
        total = counts[Severity.MEDIUM] + counts[Severity.LOW]
        summary = "No critical or high security findings." + (f" {total} lower-severity finding(s) noted." if total else "")

    return CheckResult(
        check_id=plan.check_id,
        category=plan.category,
        status=status,
        applicable=True,
        blocking=blocking,
        summary=summary,
        evidence={
            "critical": critical,
            "high": high,
            "medium": counts[Severity.MEDIUM],
            "low": counts[Severity.LOW],
        },
        started_at=started,
        completed_at=datetime.now(timezone.utc),
        duration_ms=0,
    )
