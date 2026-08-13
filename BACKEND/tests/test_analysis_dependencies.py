"""
OSV.dev's HTTP call is mocked here — the one place mocking is
appropriate in this phase's test suite, since real network flakiness
shouldn't break CI. A real, unmocked call is done once by hand during
manual verification (see BACKEND/README.md).
"""

import httpx
import pytest

from app.analysis.dependencies.aggregator import DependencyAggregator
from app.analysis.dependencies.osv_adapter import OSVAdapter, _parse_requirements
from app.models.enums import FindingCategory, Severity


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_parse_requirements_only_accepts_exact_pins():
    text = "requests==2.31.0\nflask>=2.0\n# a comment\n\nurllib3==2.0.7  # trailing comment\n-e ./local-pkg\n"
    assert _parse_requirements(text) == [("requests", "2.31.0"), ("urllib3", "2.0.7")]


def test_no_requirements_file_is_skipped_not_errored(tmp_path):
    result = OSVAdapter().scan(tmp_path)
    assert result.status == "ok"
    assert result.raw_output["skipped_reason"] == "no requirements.txt found"


def test_vulnerable_package_produces_a_finding(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("badpkg==1.0.0\ngoodpkg==2.0.0\n")

    def _fake_post(url, json, timeout):
        return _FakeResponse(
            {
                "results": [
                    {"vulns": [{"id": "GHSA-xxxx", "summary": "A known bad thing"}]},
                    {},
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", _fake_post)

    result = DependencyAggregator().scan(tmp_path)

    assert result.total_dependencies == 2
    assert result.vulnerable == 1
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.category == FindingCategory.DEPENDENCY
    assert finding.severity == Severity.HIGH
    assert finding.rule_id == "GHSA-xxxx"
    assert finding.title.startswith("badpkg==1.0.0")


def test_no_vulnerabilities_produces_no_findings(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("safepkg==1.0.0\n")
    monkeypatch.setattr(httpx, "post", lambda url, json, timeout: _FakeResponse({"results": [{}]}))

    result = DependencyAggregator().scan(tmp_path)
    assert result.total_dependencies == 1
    assert result.vulnerable == 0
    assert result.findings == []


def test_osv_http_error_propagates(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("somepkg==1.0.0\n")

    def _fake_post(url, json, timeout):
        raise httpx.ConnectTimeout("simulated network failure")

    monkeypatch.setattr(httpx, "post", _fake_post)

    with pytest.raises(httpx.HTTPError):
        DependencyAggregator().scan(tmp_path)
