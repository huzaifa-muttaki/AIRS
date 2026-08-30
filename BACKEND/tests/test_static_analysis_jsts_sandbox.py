"""
One real end-to-end run of the JS/TS analyzer group inside an actual
sandbox container (no mocks). Skipped automatically when Docker or the
node image is unavailable, so it never blocks a hermetic test run.
"""

from __future__ import annotations

import pytest

from app.analysis.static.outcomes import StaticAnalysisOutcome


def _docker_available() -> bool:
    try:
        from app.analysis.sandbox.docker_client import get_docker_client

        get_docker_client().ping()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _docker_available(), reason="Docker not available for a real sandbox run")


def _write(tmp_path, name, content):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def test_real_eslint_run_finds_a_real_issue_and_counts_lines(tmp_path):
    from app.analysis.static.js_ts import JsTsAnalyzerGroup

    _write(tmp_path, "package.json", '{"name": "airs-eslint-e2e", "private": true}\n')
    # `no-cond-assign` (AIRS Default, always "error") + a couple more lines.
    _write(
        tmp_path,
        "src/app.js",
        "function pick(x) {\n  if (x = 3) {\n    return x\n  }\n  return 0\n}\n\nmodule.exports = { pick }\n",
    )

    result = JsTsAnalyzerGroup().analyze(tmp_path)

    assert result.language == "JavaScript"
    assert result.files_analyzed == 1
    assert result.lines_analyzed == 7
    assert result.outcome in (StaticAnalysisOutcome.ANALYZED, StaticAnalysisOutcome.PARTIAL)

    eslint = next(r for r in result.tool_runs if r.raw.tool_name == "eslint")
    assert eslint.raw.status == "ok", eslint.raw.error
    assert eslint.raw.config_label == "AIRS Default"
    rules = {f.rule_id for f in eslint.findings}
    assert "no-cond-assign" in rules
    hit = next(f for f in eslint.findings if f.rule_id == "no-cond-assign")
    assert hit.file_path == "src/app.js"
    assert hit.line_number == 2
