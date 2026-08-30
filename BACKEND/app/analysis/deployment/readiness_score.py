"""
Milestone 4 — the language-neutral Software Readiness Score.

"How much evidence does AIRS have that this software is ready for
deployment?" — a number in 0..100, or `None` when a fundamental
assessment could not be completed.

Distinct from the deployment VERDICT (READY / NOT_READY / …). A project
can score 86 and still be NOT_READY (a blocking check failed); a project
can have useful evidence and still have NO legitimate number (build was
applicable but could not be assessed).

Evidence‑first and language‑neutral:
  * It is computed from the Deployment Validation Matrix — per‑check
    PASS / FAIL / NOT_APPLICABLE / NOT_ASSESSED outcomes that M1–M3
    already normalised across Python, JavaScript, TypeScript and Java
    (pip/npm/mvn install → one PASS/FAIL; docker + non‑docker startup →
    one PASS/FAIL; OSV over every ecosystem; …) — plus the per‑language
    static‑analysis OUTCOME (not its tool count).
  * PASS is positive evidence. FAIL is negative evidence.
  * NOT_APPLICABLE is excluded entirely — it neither raises nor lowers
    the score and does not count against Evidence Coverage.
  * NOT_ASSESSED / UNAVAILABLE / EXECUTION_ERROR are "no evidence" — they
    never silently become PASS. A dimension whose every applicable input
    is un‑assessed becomes `insufficient_evidence`.
  * A project is NEVER rewarded for having fewer applicable checks. The
    score is a weighted mean over the dimensions that produced real
    evidence; a dimension with no evidence is either excluded (if truly
    N/A) or drags Evidence Coverage down (if un‑assessed).

Pure: evidence in, score out. No DB, no filesystem, no network, no clock,
no randomness. `compute_readiness_score(same evidence) == same score`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.analysis.deployment.contracts import CheckResult
from app.models.enums import CheckStatus

MODEL_VERSION = "rs-1"

# Minimum share of applicable dimension weight that must be *measured*
# (not merely un-assessed) before a number is produced at all.
_MIN_EVIDENCE_COVERAGE = 0.60


@dataclass
class DimensionInput:
    check_id: str
    status: str  # "pass" | "fail" | "not_assessed" | "not_applicable" | "no_row"
    contribution: int | None  # 0..100 when the input carries real evidence, else None


@dataclass
class DimensionScore:
    key: str
    label: str
    weight: float
    value: int | None  # 0..100, or None
    state: str  # "measured" | "insufficient_evidence" | "not_applicable"
    detail: str
    inputs: list[DimensionInput] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "weight": self.weight,
            "value": self.value,
            "state": self.state,
            "detail": self.detail,
            "inputs": [
                {"check": i.check_id, "status": i.status, "contribution": i.contribution} for i in self.inputs
            ],
        }


@dataclass
class ReadinessScore:
    score: int | None
    state: str  # "scored" | "insufficient_evidence"
    reason: str
    evidence_coverage: int  # 0..100  -  measured weight / (measured + un-assessed) weight
    dimensions: list[DimensionScore]
    model_version: str = MODEL_VERSION

    def as_dict(self) -> dict:
        return {
            "modelVersion": self.model_version,
            "score": self.score,
            "state": self.state,
            "reason": self.reason,
            "evidenceCoverage": self.evidence_coverage,
            "dimensions": [d.as_dict() for d in self.dimensions],
        }


# ---------------------------------------------------------------- helpers


_STATUS_STR = {
    CheckStatus.PASS: "pass",
    CheckStatus.FAIL: "fail",
    CheckStatus.NOT_APPLICABLE: "not_applicable",
    CheckStatus.NOT_ASSESSED: "not_assessed",
}


def _by_id(checks: list[CheckResult], check_id: str) -> list[CheckResult]:
    return [c for c in checks if c.check_id == check_id]


def _input_for(checks: list[CheckResult], check_id: str, *, fail_value=0, pass_value=100) -> DimensionInput:
    """Collapse every component's copy of a check into one input. FAIL on
    any component beats PASS (a broken component is real negative
    evidence); otherwise PASS if any component passed; else the least
    informative present status."""
    rows = _by_id(checks, check_id)
    if not rows:
        return DimensionInput(check_id, "no_row", None)
    statuses = [r.status for r in rows]
    if CheckStatus.FAIL in statuses:
        return DimensionInput(check_id, "fail", fail_value)
    if CheckStatus.PASS in statuses:
        return DimensionInput(check_id, "pass", pass_value)
    if all(s == CheckStatus.NOT_APPLICABLE for s in statuses):
        return DimensionInput(check_id, "not_applicable", None)
    return DimensionInput(check_id, "not_assessed", None)


def _severity_value(counts: dict) -> int:
    c = int(counts.get("critical", 0) or 0)
    h = int(counts.get("high", 0) or 0)
    m = int(counts.get("medium", 0) or 0)
    lo = int(counts.get("low", 0) or 0)
    return max(0, 100 - (c * 40 + h * 20 + m * 8 + lo * 3))


def _resolve_dimension(
    key: str,
    label: str,
    weight: float,
    inputs: list[DimensionInput],
    *,
    detail_measured: str,
    primary_checks: set[str] = frozenset(),
) -> DimensionScore:
    """`primary_checks` are the load-bearing evidence for this dimension
    (e.g. `build.build` for Build). A FAIL on any primary check is
    authoritative - it caps the dimension value at that input's own
    contribution, so a broken build cannot be averaged back up to
    "healthy" by an incidental passing secondary check."""
    applicable = [i for i in inputs if i.status not in ("not_applicable", "no_row")]
    real = [i for i in inputs if i.contribution is not None]
    if not applicable:
        return DimensionScore(key, label, weight, None, "not_applicable",
                              "Not applicable to this project - excluded from the score.", inputs)
    if not real:
        return DimensionScore(key, label, weight, None, "insufficient_evidence",
                              "Applicable here, but AIRS could not assess it - no number is claimed.", inputs)
    value = round(sum(i.contribution for i in real) / len(real))
    primary_fail = [i.contribution for i in real if i.check_id in primary_checks and i.status == "fail"]
    if primary_fail:
        value = min(value, min(primary_fail))
    missing = [i for i in applicable if i.contribution is None]
    detail = detail_measured
    if missing:
        detail += f" ({len(missing)} of {len(applicable)} inputs could not be assessed)"
    return DimensionScore(key, label, weight, value, "measured", detail, inputs)


# ---------------------------------------------------------------- dimensions


def _build_health(checks: list[CheckResult]) -> DimensionScore:
    inputs = [
        _input_for(checks, "build.build"),
        _input_for(checks, "build.typecheck"),
        _input_for(checks, "docker.build"),
    ]
    # build.runtime_toolchain is advisory; a FAIL there means the sandbox
    # can't satisfy the declared Java version  -  genuine negative build
    # evidence, so it counts (as a softer -30, not a 0).
    tc = _by_id(checks, "build.runtime_toolchain")
    if tc:
        if any(c.status == CheckStatus.FAIL for c in tc):
            inputs.append(DimensionInput("build.runtime_toolchain", "fail", 30))
        elif any(c.status == CheckStatus.PASS for c in tc):
            inputs.append(DimensionInput("build.runtime_toolchain", "pass", 100))
    return _resolve_dimension("build", "Build Health", 0.20, inputs,
                              detail_measured="Build / type-check / image build outcomes.",
                              primary_checks={"build.build", "docker.build"})


def _runtime_health(checks: list[CheckResult], runtime_success_rate: float | None) -> DimensionScore:
    inputs = [
        _input_for(checks, "startup.startup"),
        _input_for(checks, "health.health_check"),
        _input_for(checks, "docker.container_startup"),
    ]
    if runtime_success_rate is not None:
        inputs.append(DimensionInput("runtime.k6_success_rate", "pass" if runtime_success_rate >= 99 else "fail",
                                     max(0, min(100, round(runtime_success_rate)))))
    return _resolve_dimension("runtime", "Runtime Health", 0.25, inputs,
                              detail_measured="Does the app start, stay up and answer a request.",
                              primary_checks={"startup.startup", "docker.container_startup"})


def _dependency_health(checks: list[CheckResult]) -> DimensionScore:
    inputs: list[DimensionInput] = [_input_for(checks, "dependencies.install")]
    vuln = _by_id(checks, "dependencies.vulnerabilities")
    if vuln:
        fail_rows = [c for c in vuln if c.status == CheckStatus.FAIL]
        pass_rows = [c for c in vuln if c.status == CheckStatus.PASS]
        na_rows = [c for c in vuln if c.status == CheckStatus.NOT_APPLICABLE]
        if fail_rows:
            counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
            for c in fail_rows:
                for k, v in (c.evidence.get("severityCounts") or {}).items():
                    counts[k] = counts.get(k, 0) + int(v or 0)
            inputs.append(DimensionInput("dependencies.vulnerabilities", "fail", _severity_value(counts)))
        elif pass_rows:
            inputs.append(DimensionInput("dependencies.vulnerabilities", "pass", 100))
        elif na_rows and not [c for c in vuln if c.status == CheckStatus.NOT_ASSESSED]:
            inputs.append(DimensionInput("dependencies.vulnerabilities", "not_applicable", None))
        else:
            inputs.append(DimensionInput("dependencies.vulnerabilities", "not_assessed", None))
    return _resolve_dimension("dependencies", "Dependency Health", 0.15, inputs,
                              detail_measured="Dependencies resolve, and the vuln scan's result.",
                              primary_checks={"dependencies.install"})


def _security(checks: list[CheckResult]) -> DimensionScore:
    rows = _by_id(checks, "security.static")
    inputs: list[DimensionInput] = []
    if rows:
        fail = [c for c in rows if c.status == CheckStatus.FAIL]
        passed = [c for c in rows if c.status == CheckStatus.PASS]
        if fail:
            counts = {}
            for c in fail:
                for k in ("critical", "high", "medium", "low"):
                    counts[k] = counts.get(k, 0) + int((c.evidence or {}).get(k, 0) or 0)
            inputs.append(DimensionInput("security.static", "fail", _severity_value(counts)))
        elif passed:
            inputs.append(DimensionInput("security.static", "pass", 100))
        else:
            # advisory NOT_ASSESSED  -  no security analyzer covered this
            # stack. Explicitly NOT 100: insufficient evidence.
            inputs.append(DimensionInput("security.static", "not_assessed", None))
    return _resolve_dimension("security", "Security", 0.20, inputs,
                              detail_measured="Source-code security analysis result.",
                              primary_checks={"security.static"})


def _code_quality(static_outcomes: list[str], static_finding_density: float | None) -> DimensionScore:
    outcomes = [o for o in static_outcomes if o]
    inputs: list[DimensionInput] = []
    if not outcomes:
        inputs.append(DimensionInput("static.analysis", "no_row", None))
    elif any(o in ("analyzed", "partial") for o in outcomes):
        if static_finding_density is None:
            base = 90
        else:
            # gentle: this is quality evidence, not a deployment blocker.
            base = max(40, round(100 - min(60, static_finding_density * 25)))
        status = "pass" if base >= 80 else "fail"
        if "partial" in outcomes and "analyzed" not in outcomes:
            base = max(0, base - 10)
        inputs.append(DimensionInput("static.analysis", status, base))
    elif set(outcomes) <= {"not_applicable"}:
        inputs.append(DimensionInput("static.analysis", "not_applicable", None))
    else:  # insufficient_evidence / unsupported
        inputs.append(DimensionInput("static.analysis", "not_assessed", None))
    return _resolve_dimension("code_quality", "Code Quality", 0.10, inputs,
                              detail_measured="Static analysis ran and its finding density.")


def _testing(checks: list[CheckResult]) -> DimensionScore:
    rows = _by_id(checks, "tests.execution")
    inputs: list[DimensionInput] = []
    if rows:
        if any(c.status == CheckStatus.FAIL for c in rows):
            inputs.append(DimensionInput("tests.execution", "fail", 20))
        elif any(c.status == CheckStatus.PASS for c in rows):
            inputs.append(DimensionInput("tests.execution", "pass", 100))
        else:
            # No runnable test suite (NOT_APPLICABLE = no framework) or one
            # AIRS couldn't run (NOT_ASSESSED). M5: NOT a free exclusion  - 
            # "no tests" is a real gap in deployment evidence, and letting
            # it be N/A meant deleting a *failing* test suite could raise
            # the score. Insufficient → drags Evidence Coverage and trips
            # the blind-spot cap, so removing tests can never help.
            inputs.append(DimensionInput("tests.execution", "not_assessed", None))
    return _resolve_dimension("testing", "Testing", 0.10, inputs,
                              detail_measured="Detected test suite execution result.",
                              primary_checks={"tests.execution"})


# ---------------------------------------------------------------- top level


# Dimensions that, when applicable but un-assessed, block a numeric score
# outright  -  you cannot claim readiness with no idea whether it builds or
# runs.
_FUNDAMENTAL = {"build", "runtime"}


def compute_readiness_score(
    checks: list[CheckResult],
    *,
    static_outcomes: list[str] | None = None,
    static_finding_density: float | None = None,
    runtime_success_rate: float | None = None,
) -> ReadinessScore:
    dims = [
        _build_health(checks),
        _runtime_health(checks, runtime_success_rate),
        _dependency_health(checks),
        _security(checks),
        _code_quality(static_outcomes or [], static_finding_density),
        _testing(checks),
    ]

    measured = [d for d in dims if d.state == "measured"]
    unassessed = [d for d in dims if d.state == "insufficient_evidence"]

    measured_weight = sum(d.weight for d in measured)
    accountable_weight = measured_weight + sum(d.weight for d in unassessed)
    coverage = round(100 * measured_weight / accountable_weight) if accountable_weight > 0 else 0

    # A measured FAILURE of a fundamental dimension (build or runtime) is
    # confident evidence  -  of a problem. "Insufficient evidence" means
    # "AIRS could not tell", not "it failed": when we CAN tell a project
    # doesn't build or run, we score it (low), we don't abstain.
    hard_fundamental_fail = any(
        d.key in _FUNDAMENTAL and d.state == "measured" and (d.value or 0) <= 20 for d in dims
    )

    fundamental_gap = [d for d in unassessed if d.key in _FUNDAMENTAL]
    if fundamental_gap:
        return ReadinessScore(
            None, "insufficient_evidence",
            f"{' and '.join(d.label for d in fundamental_gap)} is applicable to this project but could not be "
            f"assessed - AIRS will not put a number on readiness without it.",
            coverage, dims,
        )
    if not measured:
        return ReadinessScore(
            None, "insufficient_evidence",
            "No readiness dimension produced real evidence for this project.",
            coverage, dims,
        )
    if not hard_fundamental_fail:
        # An absolute floor as well as the relative one: a single measured
        # dimension is never enough real evidence to score readiness, no
        # matter how many others were legitimately N/A. Anti-gaming - a
        # project cannot reach a number by making everything else N/A.
        if len(measured) < 2 or measured_weight < 0.35:
            return ReadinessScore(
                None, "insufficient_evidence",
                f"Too few readiness dimensions could be measured ({len(measured)}) - not enough to score readiness.",
                coverage, dims,
            )
        if accountable_weight > 0 and (measured_weight / accountable_weight) < _MIN_EVIDENCE_COVERAGE:
            return ReadinessScore(
                None, "insufficient_evidence",
                f"Only {coverage}% of the applicable evidence could be gathered "
                f"(minimum {round(_MIN_EVIDENCE_COVERAGE * 100)}%) - not enough to score readiness.",
                coverage, dims,
            )

    score = round(sum(d.value * d.weight for d in measured) / measured_weight)

    # A known blind spot (an applicable dimension AIRS could not assess)
    # caps the headline: full marks for readiness require that AIRS was
    # actually able to look at everything that applies. The cap is soft
    # (90  -  still "generally healthy") and lifts the moment the project
    # provides the missing evidence (e.g. configures SpotBugs).
    blind_spots = [d.label for d in unassessed]
    if blind_spots and score > 90:
        score = 90
        reason = (
            f"Capped at 90  -  {' and '.join(blind_spots)} could not be assessed for this project "
            f"({coverage}% evidence coverage). Everything AIRS could measure looks healthy."
        )
    else:
        reason = f"Weighted over {len(measured)} measured dimension(s); {coverage}% evidence coverage."
    return ReadinessScore(score, "scored", reason, coverage, dims)
