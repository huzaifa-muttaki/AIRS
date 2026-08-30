"""
AnalyzerAdapter protocols — BACKEND_ARCHITECTURE.md §8. Adding a new tool
means writing one adapter and registering it in the right analyzer group
(see `orchestrator.py`); nothing else changes.

Two adapter flavours:

* `HostAnalyzerAdapter` — runs its tool as a host subprocess (the Python
  set: pylint / bandit / radon, installed into the venv via
  requirements.txt). `run(project_path)`.
* `SandboxAnalyzerAdapter` — runs its tool inside an already-started,
  isolated `CommandWorkspace` container (ESLint / tsc, and later the
  Java set), because those tools are project-local or JVM-heavy and must
  not touch the host. `run(workspace, component_path)`.

`FindingData` is a plain dataclass, not the `Finding` ORM model — adapters
have no reason to import SQLAlchemy models, and keeping them ORM-free
means they're trivially unit-testable without a DB session.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from app.models.enums import Effort, FindingCategory, Severity

if TYPE_CHECKING:  # avoid importing docker-dependent code at module load
    from app.analysis.sandbox.command_runner import CommandWorkspace


class AnalyzerStatus(str, enum.Enum):
    """Why an analyzer did or didn't produce results. NEVER collapsed
    into a boolean — "the tool wasn't available" and "the tool ran and
    found nothing" are completely different pieces of evidence, and only
    the second one can contribute to a PASS.

    String values are chosen so `status == "ok"` / `status == "error"`
    (used across the existing pipeline + persisted on AnalysisResult.status)
    keep working unchanged.
    """

    OK = "ok"  # ran, output parsed (0+ findings — 0 means "clean for what this tool checks")
    EXECUTION_ERROR = "error"  # ran but crashed / unparseable output
    UNAVAILABLE = "unavailable"  # the analyzer binary/plugin is not present and cannot be obtained without modifying the project
    NOT_APPLICABLE = "not_applicable"  # the analyzer does not fit this project (e.g. tsc with no tsconfig)


@dataclass
class FindingData:
    severity: Severity
    category: FindingCategory
    title: str
    description: str
    source_tool: str
    rule_id: str | None = None
    file_path: str | None = None
    line_number: int | None = None
    column_number: int | None = None
    reference_url: str | None = None
    effort: Effort = Effort.MEDIUM
    # The analyzer's own severity label verbatim (e.g. "CVSS:3.1 9.8 /
    # CRITICAL", "MODERATE") — kept alongside the normalized `severity`
    # so the mapping is auditable and the original is never lost.
    raw_severity: str | None = None


@dataclass
class RawToolOutput:
    tool_name: str
    status: str  # an AnalyzerStatus value
    raw_output: dict
    duration_ms: int
    error: str | None = None
    # Human-readable label for how the analyzer was configured — e.g.
    # "project config" vs "AIRS Default". Surfaced verbatim in the report
    # so the user always knows which ruleset produced a finding.
    config_label: str | None = None

    @property
    def ran(self) -> bool:
        """True only when the tool actually executed and produced usable
        output — the sole state from which 0 findings may mean 'clean'."""
        return self.status == AnalyzerStatus.OK.value


class HostAnalyzerAdapter(Protocol):
    language: str
    tool_name: str

    def run(self, project_path: Path) -> RawToolOutput: ...

    def normalize(self, raw: RawToolOutput) -> list[FindingData]: ...


class SandboxAnalyzerAdapter(Protocol):
    language: str
    tool_name: str

    def run(self, workspace: "CommandWorkspace", component_path: Path) -> RawToolOutput: ...

    def normalize(self, raw: RawToolOutput) -> list[FindingData]: ...


# Back-compat alias — existing code / tests import `AnalyzerAdapter`.
AnalyzerAdapter = HostAnalyzerAdapter
