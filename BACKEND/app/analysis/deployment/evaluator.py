"""
DeploymentReadinessEvaluator — consumes a Validation Matrix (a list of
CheckResult) and produces a DeploymentReadinessVerdict. Deterministic,
evidence-based, no percentage/weighted average anywhere in this file —
that is the entire point of Phase 2 over the existing Phase 9 scoring
engine, which this module neither reads from nor writes to.

Rules, in strict precedence order (each is checked only over
`applicable`, non-`advisory` results — a NOT_APPLICABLE check can never
affect the verdict either way, and an advisory check (e.g.
configuration.environment) is real evidence worth showing but never
downgrades the verdict):

1. Any applicable, non-advisory, blocking check with status FAIL -> NOT_READY.
2. Else, any applicable, non-advisory, blocking check with status
   NOT_ASSESSED -> INSUFFICIENT_EVIDENCE. A required check AIRS
   couldn't assess is never silently treated as passing.
3. Else, any applicable, non-advisory check (blocking or not) with
   status FAIL or NOT_ASSESSED -> CONDITIONALLY_READY (a real gap
   exists, but nothing that blocks deployment on its own).
4. Else -> READY.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.analysis.deployment.contracts import CheckResult
from app.models.enums import CheckStatus, DeploymentReadinessVerdict


@dataclass
class EvaluationResult:
    verdict: DeploymentReadinessVerdict
    reason: str


def evaluate(checks: list[CheckResult]) -> EvaluationResult:
    # Advisory checks are shown in the matrix but never move the verdict.
    applicable = [c for c in checks if c.applicable and not c.advisory]

    blocking_fails = [c for c in applicable if c.blocking and c.status == CheckStatus.FAIL]
    if blocking_fails:
        ids = ", ".join(c.check_id for c in blocking_fails)
        return EvaluationResult(
            verdict=DeploymentReadinessVerdict.NOT_READY,
            reason=f"Blocking check(s) failed: {ids}.",
        )

    blocking_not_assessed = [c for c in applicable if c.blocking and c.status == CheckStatus.NOT_ASSESSED]
    if blocking_not_assessed:
        ids = ", ".join(c.check_id for c in blocking_not_assessed)
        return EvaluationResult(
            verdict=DeploymentReadinessVerdict.INSUFFICIENT_EVIDENCE,
            reason=f"Required check(s) could not be assessed: {ids}.",
        )

    non_blocking_gaps = [
        c for c in applicable if c.status in (CheckStatus.FAIL, CheckStatus.NOT_ASSESSED)
    ]
    if non_blocking_gaps:
        ids = ", ".join(c.check_id for c in non_blocking_gaps)
        return EvaluationResult(
            verdict=DeploymentReadinessVerdict.CONDITIONALLY_READY,
            reason=f"No blocking failures, but non-blocking gap(s) exist: {ids}.",
        )

    return EvaluationResult(
        verdict=DeploymentReadinessVerdict.READY,
        reason="All applicable checks passed, no blocking failures or unassessed required checks.",
    )
