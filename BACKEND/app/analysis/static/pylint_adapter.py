import json
import subprocess
import time
from pathlib import Path

from app.analysis.static.base import FindingData, RawToolOutput
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

_TYPE_TO_SEVERITY = {
    "fatal": Severity.HIGH,
    "error": Severity.HIGH,
    "warning": Severity.MEDIUM,
    "refactor": Severity.LOW,
    "convention": Severity.LOW,
}


class PylintAdapter:
    language = "python"
    tool_name = "pylint"

    def run(self, project_path: Path) -> RawToolOutput:
        started = time.monotonic()
        try:
            result = subprocess.run(
                ["pylint", "--output-format=json", "--recursive=y", str(project_path)],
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
            messages = json.loads(result.stdout) if result.stdout.strip() else []
        except json.JSONDecodeError as exc:
            return RawToolOutput(
                tool_name=self.tool_name,
                status="error",
                raw_output={"stderr": result.stderr},
                duration_ms=duration_ms,
                error=f"could not parse pylint output: {exc}",
            )

        return RawToolOutput(
            tool_name=self.tool_name, status="ok", raw_output={"messages": messages}, duration_ms=duration_ms
        )

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if raw.status != "ok":
            return []
        findings = []
        for msg in raw.raw_output.get("messages", []):
            severity = _TYPE_TO_SEVERITY.get(msg.get("type"), Severity.LOW)
            symbol = msg.get("symbol", "")
            message = msg.get("message", "Pylint finding")
            findings.append(
                FindingData(
                    severity=severity,
                    category=FindingCategory.MAINTAINABILITY,
                    title=message,
                    description=f"{symbol}: {message}" if symbol else message,
                    source_tool=self.tool_name,
                    rule_id=msg.get("message-id"),
                    file_path=msg.get("path"),
                    line_number=msg.get("line"),
                    effort=Effort.SMALL,
                )
            )
        return findings
