"""
OSVAdapter — BACKEND_ARCHITECTURE.md §9. MVP dependency source: OSV.dev's
free, keyless batch vulnerability API. Parses `requirements.txt` only —
exact `package==version` pins are queryable against OSV; ranges, extras,
and comments are skipped rather than guessed at. `pyproject.toml`/
`Pipfile.lock` parsing is deferred, not built speculatively.
"""

import re
import time
from pathlib import Path

import httpx

from app.analysis.dependencies.base import DependencyScanOutput
from app.analysis.static.base import FindingData
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"

_REQUIREMENT_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([A-Za-z0-9.\-+!]+)\s*$")


def _parse_requirements(text: str) -> list[tuple[str, str]]:
    packages = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        match = _REQUIREMENT_LINE.match(line)
        if match:
            packages.append((match.group(1), match.group(2)))
    return packages


class OSVAdapter:
    source_name = "osv"

    def scan(self, project_path: Path) -> DependencyScanOutput:
        started = time.monotonic()
        requirements_file = project_path / "requirements.txt"
        if not requirements_file.is_file():
            return DependencyScanOutput(
                source_name=self.source_name,
                status="ok",
                raw_output={"packages": [], "results": [], "skipped_reason": "no requirements.txt found"},
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        packages = _parse_requirements(requirements_file.read_text(errors="replace"))
        if not packages:
            return DependencyScanOutput(
                source_name=self.source_name,
                status="ok",
                raw_output={"packages": [], "results": [], "skipped_reason": "no exact-pinned packages found"},
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        queries = [{"package": {"name": name, "ecosystem": "PyPI"}, "version": version} for name, version in packages]
        # httpx.HTTPError propagates to the caller (app/worker/tasks.py's
        # dependency_validation task) deliberately — that task carries
        # autoretry_for=(httpx.HTTPError,) per BACKEND_ARCHITECTURE.md §4,
        # so a transient OSV outage is retried, not silently swallowed.
        response = httpx.post(OSV_BATCH_URL, json={"queries": queries}, timeout=settings.osv_request_timeout_seconds)
        response.raise_for_status()
        results = response.json().get("results", [])

        return DependencyScanOutput(
            source_name=self.source_name,
            status="ok",
            raw_output={"packages": packages, "results": results},
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def normalize(self, raw: DependencyScanOutput) -> list[FindingData]:
        if raw.status != "ok":
            return []
        packages = raw.raw_output.get("packages", [])
        results = raw.raw_output.get("results", [])
        findings = []
        for (name, version), result in zip(packages, results):
            for vuln in result.get("vulns", []) or []:
                vuln_id = vuln.get("id", "UNKNOWN")
                summary = vuln.get("summary") or (vuln.get("details") or "Known vulnerability")[:200]
                findings.append(
                    FindingData(
                        # OSV doesn't expose a uniformly-shaped severity
                        # field across all its data sources (CVSS vector
                        # parsing would be needed for real fidelity) — a
                        # confirmed match is always treated as HIGH
                        # rather than fabricating a more precise score.
                        severity=Severity.HIGH,
                        category=FindingCategory.DEPENDENCY,
                        title=f"{name}=={version}: {vuln_id}",
                        description=summary,
                        source_tool=self.source_name,
                        rule_id=vuln_id,
                        file_path="requirements.txt",
                        effort=Effort.MEDIUM,
                    )
                )
        return findings
