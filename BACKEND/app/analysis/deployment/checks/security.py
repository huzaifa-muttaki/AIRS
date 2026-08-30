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


# Analyzers that actually assess security when they run successfully.
# Bandit (Python) always does. SpotBugs (Java) carries real security bug
# patterns. ESLint (JS/TS) does only when the project supplied its own
# config (real projects that configure ESLint almost always include a
# security plugin; the AIRS Default ruleset deliberately does NOT).
_SECURITY_CAPABLE_TOOLS = {"bandit", "spotbugs"}


def _security_was_assessed(db: Session, job_id: str) -> bool:
    rows = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS)
        .all()
    )
    for r in rows:
        if r.status != "ok":
            continue
        if r.tool_name in _SECURITY_CAPABLE_TOOLS:
            return True
        if r.tool_name == "eslint" and (r.raw_output or {}).get("config_label") == "project config":
            return True
    return False


def run(plan: PlannedCheck, db: Session, job_id: str) -> CheckResult:
    static_ran = (
        db.query(AnalysisResult)
        .filter(AnalysisResult.job_id == job_id, AnalysisResult.stage == PipelineStage.STATIC_ANALYSIS)
        .first()
        is not None
    )
    if not static_ran:
        return not_assessed_result(plan, "Static analysis has not run for this job yet.")
    if not _security_was_assessed(db, job_id):
        # AIRS has no built-in security analyzer for this stack (Bandit is
        # Python-only; JS/Java rely on the project's own configured
        # tooling). That is an AIRS coverage limitation, not a project
        # gap — surfaced as advisory evidence (shown, never a PASS) that
        # does not by itself downgrade the deployment verdict.
        return not_assessed_result(
            plan,
            "Advisory: no security-specific static analyzer covered this project's language(s). AIRS's "
            "built-in security scanning is Python-only (Bandit); for other stacks it relies on the "
            "project's own configured tooling (e.g. eslint-plugin-security, SpotBugs). This is not a "
            "pass — security was not assessed — and it does not change the deployment verdict.",
            advisory=True,
        )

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
