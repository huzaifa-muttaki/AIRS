"""
Dependency evidence model — BACKEND_ARCHITECTURE.md §9, Milestone 2.

Every supported project's dependency picture is one or more
`EcosystemResult`s (one per detected manifest/ecosystem in a component),
each carrying an honest `DependencyAnalysisOutcome`. The non-negotiable
rule: "no known vulnerabilities" (a scanner that ran) is a completely
different state from "scanner did not run" — they must never both read
as PASS.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from app.analysis.static.base import FindingData


class DependencyEcosystem(str, enum.Enum):
    PYPI = "PyPI"
    NPM = "npm"
    MAVEN = "Maven"


class DependencyAnalysisOutcome(str, enum.Enum):
    ANALYZED = "analyzed"  # scanner ran and queried the vuln DB over >=1 resolved dependency
    NO_DEPENDENCIES = "no_dependencies"  # manifest present, declares zero deps -> NOT_APPLICABLE
    NOT_DETECTED = "not_detected"  # no dependency manifest for this component at all
    UNAVAILABLE = "unavailable"  # the scanner / vuln DB could not be reached or the resolver could not run
    ERROR = "error"  # a manifest/lockfile was present but malformed / unparseable
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"  # deps declared, but AIRS could not resolve concrete name==version pairs to scan


@dataclass
class Package:
    name: str
    version: str
    ecosystem: DependencyEcosystem
    direct: bool = True
    source_file: str | None = None  # the manifest/lockfile this came from (project-relative)


@dataclass
class Vulnerability:
    package: str
    version: str
    ecosystem: DependencyEcosystem
    advisory_id: str  # CVE / GHSA / OSV id
    aliases: list[str]
    severity: str  # normalized: "critical" | "high" | "medium" | "low"
    raw_severity: str | None  # the scanner's own label (CVSS vector/score, "MODERATE", …), verbatim
    summary: str
    reference_url: str | None


@dataclass
class EcosystemResult:
    ecosystem: DependencyEcosystem
    outcome: DependencyAnalysisOutcome
    source_file: str | None  # manifest AIRS read
    lockfile_used: bool  # True when a fully-resolved lockfile / resolved graph was scanned
    package_count: int
    scanner: str  # "osv.dev" — the vuln source that actually ran (or would have)
    vulnerabilities: list[Vulnerability] = field(default_factory=list)
    detail: str = ""  # human-readable explanation of the outcome
    component_id: str | None = None
    component_role: str | None = None
    component_language: str | None = None


@dataclass
class DependencyRunResult:
    ecosystems: list[EcosystemResult] = field(default_factory=list)

    @property
    def total_dependencies(self) -> int:
        return sum(e.package_count for e in self.ecosystems if e.outcome == DependencyAnalysisOutcome.ANALYZED)

    @property
    def vulnerable(self) -> int:
        """Distinct vulnerable packages across all analyzed ecosystems."""
        seen: set[tuple[str, str]] = set()
        for e in self.ecosystems:
            for v in e.vulnerabilities:
                seen.add((e.ecosystem.value, v.package))
        return len(seen)

    @property
    def findings(self) -> list[FindingData]:
        out: list[FindingData] = []
        for e in self.ecosystems:
            for v in e.vulnerabilities:
                out.append(_vuln_to_finding(v, e.source_file))
        return out


def _vuln_to_finding(v: Vulnerability, source_file: str | None) -> FindingData:
    from app.models.enums import Effort, FindingCategory, Severity

    sev = {
        "critical": Severity.CRITICAL,
        "high": Severity.HIGH,
        "medium": Severity.MEDIUM,
        "low": Severity.LOW,
    }.get(v.severity, Severity.MEDIUM)
    alias_str = f" (also {', '.join(v.aliases)})" if v.aliases else ""
    return FindingData(
        severity=sev,
        category=FindingCategory.DEPENDENCY,
        title=f"{v.package}=={v.version}: {v.advisory_id}",
        description=f"{v.summary}{alias_str}".strip(),
        source_tool="osv",
        rule_id=v.advisory_id,
        file_path=source_file,
        reference_url=v.reference_url,
        raw_severity=v.raw_severity,
        effort=Effort.MEDIUM,
    )
