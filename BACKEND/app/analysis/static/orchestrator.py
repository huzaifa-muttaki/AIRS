"""
StaticAnalysisOrchestrator — BACKEND_ARCHITECTURE.md §8. Runs every
registered adapter over an extracted project tree. Each adapter's
failure (missing binary, crash, bad output) is caught independently —
one broken tool doesn't take the other two down, and doesn't fail the
whole pipeline stage; see app/worker/tasks.py for how the stage itself
only hard-fails on something more fundamental than a single tool
misbehaving.

No language/framework auto-detection: the product only advertises Python
(`SUPPORTED_TECH` in src/pages/UploadProject.tsx), so this always runs
the Python adapter set. Real multi-language dispatch is deferred to
whenever JS/TS support is prioritized, per BACKEND_ARCHITECTURE.md §8.
"""

from dataclasses import dataclass
from pathlib import Path

from app.analysis.static.bandit_adapter import BanditAdapter
from app.analysis.static.base import FindingData, RawToolOutput
from app.analysis.static.pylint_adapter import PylintAdapter
from app.analysis.static.radon_adapter import RadonAdapter

ADAPTERS = [PylintAdapter(), BanditAdapter(), RadonAdapter()]


@dataclass
class ToolRunResult:
    raw: RawToolOutput
    findings: list[FindingData]


@dataclass
class StaticAnalysisRunResult:
    files_scanned: int
    lines_scanned: int
    tool_runs: list[ToolRunResult]

    @property
    def findings(self) -> list[FindingData]:
        return [f for run in self.tool_runs for f in run.findings]

    @property
    def tool_results(self) -> list[RawToolOutput]:
        return [run.raw for run in self.tool_runs]


class StaticAnalysisOrchestrator:
    def run(self, project_path: Path) -> StaticAnalysisRunResult:
        scanned_files = list(project_path.rglob("*.py"))
        files_scanned = len(scanned_files)
        lines_scanned = sum(_count_source_lines(f) for f in scanned_files)

        tool_runs: list[ToolRunResult] = []

        for adapter in ADAPTERS:
            try:
                raw = adapter.run(project_path)
            except Exception as exc:  # an adapter bug shouldn't take the other two down
                raw = RawToolOutput(
                    tool_name=adapter.tool_name, status="error", raw_output={}, duration_ms=0, error=str(exc)
                )

            try:
                tool_findings = adapter.normalize(raw)
            except Exception:
                tool_findings = []

            for finding in tool_findings:
                if finding.file_path:
                    finding.file_path = _relativize(finding.file_path, project_path)

            tool_runs.append(ToolRunResult(raw=raw, findings=tool_findings))

        return StaticAnalysisRunResult(files_scanned=files_scanned, lines_scanned=lines_scanned, tool_runs=tool_runs)


def _count_source_lines(file_path: Path) -> int:
    """Non-blank line count for one scanned file — the same `*.py` set
    `files_scanned` counts, not re-discovered. Blank/whitespace-only
    lines don't count as source; a file that can't be decoded as text
    (unexpected for something matched by `*.py`, but not impossible)
    contributes 0 rather than raising and losing the whole report."""
    try:
        text = file_path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError):
        return 0
    return sum(1 for line in text.splitlines() if line.strip())


def _relativize(file_path: str, project_path: Path) -> str:
    """Findings carry paths relative to the project root, not the
    ephemeral scratch directory they were extracted into (which is
    deleted before this result is ever read back)."""
    try:
        return str(Path(file_path).resolve().relative_to(project_path.resolve()))
    except ValueError:
        return file_path
