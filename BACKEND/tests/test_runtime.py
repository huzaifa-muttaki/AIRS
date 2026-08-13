"""
k6 and Docker stats are mocked here — same reasoning as test_sandbox.py.
Real load-test verification happens manually, and only if k6 is
installed (see BACKEND/README.md).
"""

from pathlib import Path
from unittest.mock import MagicMock

import docker.errors

from app.analysis.runtime.load_test import K6Result, K6Run, K6Runner
from app.analysis.runtime.resource_sampler import ResourceSampler, _cpu_percent, _memory_percent


def test_k6_runner_reports_not_installed(monkeypatch):
    monkeypatch.setattr("app.analysis.runtime.load_test.shutil.which", lambda _: None)
    assert K6Runner().is_installed() is False


def test_k6_collect_parses_summary(tmp_path: Path):
    fake_process = MagicMock()
    fake_process.communicate.return_value = ("", "")
    fake_process.returncode = 0

    summary_path = tmp_path / "summary.json"
    summary_path.write_text(
        '{"metrics": {'
        '"http_req_duration": {"values": {"p(95)": 123.4}},'
        '"http_req_failed": {"values": {"rate": 0.02}},'
        '"http_reqs": {"values": {"count": 500}}'
        "}}"
    )
    run = K6Run(process=fake_process, script_dir=tmp_path, summary_path=summary_path, started=0.0)

    result = K6Runner().collect(run)
    assert result.status == "ok"
    assert result.p95_response_time_ms == 123.4
    assert result.total_requests == 500
    assert result.error_rate_percent == 2.0
    assert result.api_success_rate_percent == 98.0


def test_k6_collect_handles_missing_summary(tmp_path: Path):
    fake_process = MagicMock()
    fake_process.communicate.return_value = ("", "some stderr")
    fake_process.returncode = 1
    run = K6Run(process=fake_process, script_dir=tmp_path, summary_path=tmp_path / "missing.json", started=0.0)

    result = K6Runner().collect(run)
    assert result.status == "error"


def test_k6_result_defaults_are_not_fabricated():
    result = K6Result(status="error", reason="boom")
    assert result.p95_response_time_ms is None
    assert result.total_requests == 0


def test_cpu_percent_computation():
    stats = {
        "cpu_stats": {"cpu_usage": {"total_usage": 200}, "system_cpu_usage": 1000, "online_cpus": 2},
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 800},
    }
    assert _cpu_percent(stats) == 100.0


def test_cpu_percent_handles_zero_deltas():
    stats = {
        "cpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 500},
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 500},
    }
    assert _cpu_percent(stats) == 0.0


def test_memory_percent_computation():
    stats = {"memory_stats": {"usage": 256 * 1024 * 1024, "limit": 512 * 1024 * 1024}}
    assert _memory_percent(stats) == 50.0


def test_resource_sampler_returns_none_for_missing_container(monkeypatch):
    fake_client = MagicMock()
    fake_client.containers.get.side_effect = docker.errors.NotFound("gone")
    monkeypatch.setattr("app.analysis.runtime.resource_sampler.get_docker_client", lambda: fake_client)

    assert ResourceSampler().sample_one("whatever") is None


def test_resource_sampler_returns_a_real_reading(monkeypatch):
    fake_container = MagicMock()
    fake_container.stats.return_value = {
        "cpu_stats": {"cpu_usage": {"total_usage": 200}, "system_cpu_usage": 1000, "online_cpus": 1},
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 900},
        "memory_stats": {"usage": 100, "limit": 1000},
    }
    fake_client = MagicMock()
    fake_client.containers.get.return_value = fake_container
    monkeypatch.setattr("app.analysis.runtime.resource_sampler.get_docker_client", lambda: fake_client)

    sample = ResourceSampler().sample_one("abc123")
    assert sample is not None
    assert sample.memory == 10.0
