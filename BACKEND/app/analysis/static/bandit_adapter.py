import json
import subprocess
import time
from pathlib import Path

from app.analysis.static.base import FindingData, RawToolOutput
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

_SEVERITY_MAP = {
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
}


class BanditAdapter:
    language = "python"
    tool_name = "bandit"

    def run(self, project_path: Path) -> RawToolOutput:
        started = time.monotonic()
        try:
            result = subprocess.run(
                ["bandit", "-r", "-f", "json", str(project_path)],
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
        # bandit exits non-zero when it finds issues — that's not a crash,
        # only an unparseable stdout is.
        try:
            payload = json.loads(result.stdout) if result.stdout.strip() else {"results": []}
        except json.JSONDecodeError as exc:
            return RawToolOutput(
                tool_name=self.tool_name,
                status="error",
                raw_output={"stderr": result.stderr},
                duration_ms=duration_ms,
                error=f"could not parse bandit output: {exc}",
            )

        return RawToolOutput(tool_name=self.tool_name, status="ok", raw_output=payload, duration_ms=duration_ms)

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if raw.status != "ok":
            return []
        findings = []
        for item in raw.raw_output.get("results", []):
            test_id = item.get("test_id", "")
            issue_text = item.get("issue_text", "Bandit finding")
            findings.append(
                FindingData(
                    severity=_SEVERITY_MAP.get(item.get("issue_severity"), Severity.LOW),
                    category=FindingCategory.SECURITY,
                    title=issue_text,
                    description=f"{test_id}: {issue_text}" if test_id else issue_text,
                    source_tool=self.tool_name,
                    rule_id=test_id or None,
                    file_path=item.get("filename"),
                    line_number=item.get("line_number"),
                    effort=Effort.MEDIUM,
                )
            )
        return findings
