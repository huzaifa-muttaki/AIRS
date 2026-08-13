import json
import subprocess
import time
from pathlib import Path

from app.analysis.static.base import FindingData, RawToolOutput
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

# Radon grades A-F by cyclomatic complexity; A-C are considered fine and
# don't become findings — only D and worse (elevated/high complexity).
_RANK_TO_SEVERITY = {
    "D": Severity.MEDIUM,
    "E": Severity.MEDIUM,
    "F": Severity.HIGH,
}


class RadonAdapter:
    language = "python"
    tool_name = "radon"

    def run(self, project_path: Path) -> RawToolOutput:
        started = time.monotonic()
        try:
            result = subprocess.run(
                ["radon", "cc", "-j", str(project_path)],
                capture_output=True,
                text=True,
                timeout=settings.analysis_subprocess_timeout_seconds,
            )
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
            return RawToolOutput(
                tool_name=self.tool_name,
                status="error",
                raw_output={},
                duration_ms=int((time.monotonic() - started) * 1000),
                error=str(exc),
            )

        duration_ms = int((time.monotonic() - started) * 1000)
        try:
            payload = json.loads(result.stdout) if result.stdout.strip() else {}
        except json.JSONDecodeError as exc:
            return RawToolOutput(
                tool_name=self.tool_name,
                status="error",
                raw_output={"stderr": result.stderr},
                duration_ms=duration_ms,
                error=f"could not parse radon output: {exc}",
            )

        return RawToolOutput(tool_name=self.tool_name, status="ok", raw_output=payload, duration_ms=duration_ms)

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if raw.status != "ok":
            return []
        findings = []
        for file_path, blocks in raw.raw_output.items():
            for block in blocks:
                rank = block.get("rank")
                if rank not in _RANK_TO_SEVERITY:
                    continue
                name = block.get("name", "block")
                complexity = block.get("complexity")
                findings.append(
                    FindingData(
                        severity=_RANK_TO_SEVERITY[rank],
                        category=FindingCategory.ARCHITECTURE,
                        title=f"{name} has high cyclomatic complexity ({complexity}, rank {rank})",
                        description=(
                            f"Cyclomatic complexity {complexity} (rank {rank}) in "
                            f"{block.get('type', 'block')} '{name}'"
                        ),
                        source_tool=self.tool_name,
                        rule_id=f"radon-cc-rank-{rank}",
                        file_path=file_path,
                        line_number=block.get("lineno"),
                        effort=Effort.LARGE,
                    )
                )
        return findings
