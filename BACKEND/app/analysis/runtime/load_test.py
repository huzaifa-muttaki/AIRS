"""
K6Runner — invokes k6 as a subprocess against the sandboxed container's
published port, per BACKEND_ARCHITECTURE.md §10. MVP script hits `/`
only — OpenAPI-based route auto-discovery is explicitly deferred, not
built (real fragility for little payoff: reliably parsing an arbitrary
app's OpenAPI schema is its own project).

Split into `start`/`collect` (not one blocking call) so
`runtime_analysis_task` can interleave `ResourceSampler` polling with
k6's run instead of the two happening one after another — matching
§10's "concurrently: a resource sampler polls..." wording.
"""

import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings

settings = get_settings()

_K6_SCRIPT = """\
import http from 'k6/http';

export const options = {{
  vus: {vus},
  duration: '{duration}s',
}};

export default function () {{
  http.get('{base_url}/');
}}
"""


@dataclass
class K6Result:
    status: str  # "ok" | "not_installed" | "error"
    p95_response_time_ms: float | None = None
    api_success_rate_percent: float | None = None
    error_rate_percent: float | None = None
    total_requests: int = 0
    raw_summary: dict | None = None
    reason: str | None = None
    duration_ms: int = 0


@dataclass
class K6Run:
    process: subprocess.Popen
    script_dir: Path
    summary_path: Path
    started: float


class K6Runner:
    def is_installed(self) -> bool:
        return shutil.which(settings.k6_binary_path) is not None

    def start(self, base_url: str) -> K6Run:
        script_dir = Path(tempfile.mkdtemp(prefix="airs-k6-"))
        script_path = script_dir / "script.js"
        summary_path = script_dir / "summary.json"
        script_path.write_text(
            _K6_SCRIPT.format(
                vus=settings.runtime_load_test_vus,
                duration=settings.runtime_load_test_duration_seconds,
                base_url=base_url,
            )
        )
        process = subprocess.Popen(
            [settings.k6_binary_path, "run", f"--summary-export={summary_path}", str(script_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return K6Run(process=process, script_dir=script_dir, summary_path=summary_path, started=time.monotonic())

    def collect(self, run: K6Run) -> K6Result:
        """Blocks until the process exits (should already be finished or
        close to it by the time the caller calls this, since it's driven
        by the same duration as the resource sampler's own wait loop)."""
        timeout = settings.runtime_load_test_duration_seconds + settings.analysis_subprocess_timeout_seconds
        try:
            _stdout, stderr = run.process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            run.process.kill()
            run.process.communicate()
            shutil.rmtree(run.script_dir, ignore_errors=True)
            return K6Result(
                status="error",
                reason="k6 did not finish within the expected time and was killed.",
                duration_ms=int((time.monotonic() - run.started) * 1000),
            )

        duration_ms = int((time.monotonic() - run.started) * 1000)
        try:
            if not run.summary_path.is_file():
                return K6Result(
                    status="error",
                    reason=f"k6 produced no summary (exit {run.process.returncode}): {stderr[-500:]}",
                    duration_ms=duration_ms,
                )
            summary = json.loads(run.summary_path.read_text())
        finally:
            shutil.rmtree(run.script_dir, ignore_errors=True)

        metrics = summary.get("metrics", {})
        duration_metric = metrics.get("http_req_duration", {}).get("values", {})
        failed_metric = metrics.get("http_req_failed", {}).get("values", {})
        reqs_metric = metrics.get("http_reqs", {}).get("values", {})

        failed_rate = failed_metric.get("rate", 0.0) * 100
        return K6Result(
            status="ok",
            p95_response_time_ms=duration_metric.get("p(95)"),
            api_success_rate_percent=round(100 - failed_rate, 2),
            error_rate_percent=round(failed_rate, 2),
            total_requests=int(reqs_metric.get("count", 0)),
            raw_summary=summary,
            duration_ms=duration_ms,
        )
