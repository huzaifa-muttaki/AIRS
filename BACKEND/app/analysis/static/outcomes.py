"""
Per-language static-analysis evidence state.

The non-negotiable rule (see the product brief): if an analyzer did not
actually analyze the source, AIRS must not report PASS. This module turns
"which analyzers ran, and how" into one honest `StaticAnalysisOutcome`
per language, which every downstream consumer (coverage status, the
report summary, the deployment security check, the frontend) reads
instead of inferring from raw row counts.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from app.analysis.static.base import AnalyzerStatus, FindingData, RawToolOutput


class StaticAnalysisOutcome(str, enum.Enum):
    ANALYZED = "analyzed"  # >=1 applicable analyzer ran OK over >=1 file
    PARTIAL = "partial"  # some applicable analyzers ran OK, others were unavailable / errored
    NOT_APPLICABLE = "not_applicable"  # language detected but 0 source files after excludes
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"  # files exist, but every applicable analyzer was unavailable / errored
    UNSUPPORTED = "unsupported"  # AIRS has no analyzer group for this language at all


@dataclass
class ToolRunResult:
    raw: RawToolOutput
    findings: list[FindingData]


@dataclass
class LanguageAnalysisResult:
    language: str
    files_analyzed: int
    lines_analyzed: int
    tool_runs: list[ToolRunResult] = field(default_factory=list)
    outcome: StaticAnalysisOutcome = StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE

    @property
    def findings(self) -> list[FindingData]:
        return [f for run in self.tool_runs for f in run.findings]


def compute_outcome(
    *,
    supported: bool,
    files_analyzed: int,
    tool_runs: list[ToolRunResult],
) -> StaticAnalysisOutcome:
    """Derive the honest evidence state.

    - no analyzer group for the language           -> UNSUPPORTED
    - 0 applicable source files                     -> NOT_APPLICABLE
    - >=1 analyzer ran OK, none unavailable/errored -> ANALYZED
    - >=1 analyzer ran OK, some could not           -> PARTIAL
    - files exist but nothing ran OK                -> INSUFFICIENT_EVIDENCE
    """
    if not supported:
        return StaticAnalysisOutcome.UNSUPPORTED
    if files_analyzed == 0:
        return StaticAnalysisOutcome.NOT_APPLICABLE

    # NOT_APPLICABLE tool runs don't count for or against coverage — the
    # tool correctly determined it doesn't fit (e.g. tsc on a pure-JS
    # project). Only OK / UNAVAILABLE / EXECUTION_ERROR matter here.
    considered = [r for r in tool_runs if r.raw.status != AnalyzerStatus.NOT_APPLICABLE.value]
    ran_ok = [r for r in considered if r.raw.status == AnalyzerStatus.OK.value]
    could_not = [
        r
        for r in considered
        if r.raw.status in (AnalyzerStatus.UNAVAILABLE.value, AnalyzerStatus.EXECUTION_ERROR.value)
    ]

    if not ran_ok:
        return StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE
    if could_not:
        return StaticAnalysisOutcome.PARTIAL
    return StaticAnalysisOutcome.ANALYZED


# Outcome -> the persisted `coverage` string the report summary and the
# scoring aggregator consume. "measured" is the ONLY value that unlocks
# numeric signals / a security PASS.
_OUTCOME_TO_COVERAGE = {
    StaticAnalysisOutcome.ANALYZED: "measured",
    StaticAnalysisOutcome.PARTIAL: "partial",
    StaticAnalysisOutcome.NOT_APPLICABLE: "no_coverage",
    StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE: "no_coverage",
    StaticAnalysisOutcome.UNSUPPORTED: "unsupported",
}


def outcome_to_coverage(outcome: StaticAnalysisOutcome) -> str:
    return _OUTCOME_TO_COVERAGE[outcome]


def rollup_coverage(results: list[LanguageAnalysisResult]) -> str:
    """One project-level coverage string from the per-language results.
    'measured' if any language was genuinely analyzed; else the most
    informative non-measured state."""
    if not results:
        return "no_coverage"
    coverages = {outcome_to_coverage(r.outcome) for r in results}
    if "measured" in coverages:
        return "measured"
    if "partial" in coverages:
        return "partial"
    if coverages == {"unsupported"}:
        return "unsupported"
    return "no_coverage"
