"""
DependencyAggregator — BACKEND_ARCHITECTURE.md §9. MVP runs exactly one
source (OSV); additional sources are additive to SOURCES, not a redesign.
"""

from dataclasses import dataclass
from pathlib import Path

from app.analysis.dependencies.base import DependencyScanOutput
from app.analysis.dependencies.osv_adapter import OSVAdapter
from app.analysis.static.base import FindingData

SOURCES = [OSVAdapter()]


@dataclass
class DependencyRunResult:
    total_dependencies: int
    vulnerable: int
    source_results: list[DependencyScanOutput]
    findings: list[FindingData]
    skipped_reason: str | None = None


class DependencyAggregator:
    def scan(self, project_path: Path) -> DependencyRunResult:
        source_results: list[DependencyScanOutput] = []
        findings: list[FindingData] = []
        total_dependencies = 0
        skipped_reason = None

        for source in SOURCES:
            raw = source.scan(project_path)  # network errors propagate — see osv_adapter.py's comment
            source_results.append(raw)
            total_dependencies = max(total_dependencies, len(raw.raw_output.get("packages", [])))
            skipped_reason = raw.raw_output.get("skipped_reason") or skipped_reason
            findings.extend(source.normalize(raw))

        # Distinct vulnerable packages, not distinct vulnerabilities — a
        # package with 2 CVEs still counts once toward "how many of your
        # dependencies are vulnerable". Findings encode "name==version"
        # before the first ":" in their title (see osv_adapter.py).
        vulnerable = len({f.title.split(":")[0] for f in findings})

        return DependencyRunResult(
            total_dependencies=total_dependencies,
            vulnerable=vulnerable,
            source_results=source_results,
            findings=findings,
            skipped_reason=skipped_reason,
        )
