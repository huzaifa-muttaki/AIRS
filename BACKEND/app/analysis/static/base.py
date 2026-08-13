"""
AnalyzerAdapter protocol — BACKEND_ARCHITECTURE.md §8. Adding a new tool
means writing one adapter and registering it in
`orchestrator.py`'s `ADAPTERS` list; nothing else changes.

`FindingData` is a plain dataclass, not the `Finding` ORM model — adapters
have no reason to import SQLAlchemy models, and keeping them ORM-free
means they're trivially unit-testable without a DB session.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.models.enums import Effort, FindingCategory, Severity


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
    effort: Effort = Effort.MEDIUM


@dataclass
class RawToolOutput:
    tool_name: str
    status: str  # "ok" | "error"
    raw_output: dict
    duration_ms: int
    error: str | None = None


class AnalyzerAdapter(Protocol):
    language: str
    tool_name: str

    def run(self, project_path: Path) -> RawToolOutput: ...

    def normalize(self, raw: RawToolOutput) -> list[FindingData]: ...
