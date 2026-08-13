"""
DependencySourceAdapter protocol — BACKEND_ARCHITECTURE.md §9.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.analysis.static.base import FindingData


@dataclass
class DependencyScanOutput:
    source_name: str
    status: str  # "ok" | "error"
    raw_output: dict
    duration_ms: int
    error: str | None = None


class DependencySourceAdapter(Protocol):
    source_name: str

    def scan(self, project_path: Path) -> DependencyScanOutput: ...

    def normalize(self, raw: DependencyScanOutput) -> list[FindingData]: ...
