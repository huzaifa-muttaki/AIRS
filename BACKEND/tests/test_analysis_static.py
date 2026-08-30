"""
Runs the real pylint/bandit/radon binaries against small fixture files —
these are pure-Python pip packages (installed via requirements.txt), so
this is fully hermetic (no network, no Docker) while still exercising
the real subprocess path, not a mock of it.
"""

from app.analysis.static.orchestrator import StaticAnalysisOrchestrator
from app.models.enums import FindingCategory


def _write(tmp_path, name: str, content: str):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def test_orchestrator_finds_real_issues_across_all_three_tools(tmp_path):
    # unused import + unused variable -> pylint findings
    _write(tmp_path, "bad_lint.py", "import os\n\n\ndef f():\n    x = 1\n    return 2\n")

    # eval() of untrusted input -> bandit finding
    _write(tmp_path, "bad_security.py", "def run(user_input):\n    return eval(user_input)\n")

    branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(30))
    _write(tmp_path, "bad_complexity.py", f"def classify(x):\n{branches}\n    return -1\n")

    result = StaticAnalysisOrchestrator().run(tmp_path)

    assert result.files_scanned == 3
    assert len(result.tool_runs) == 3
    for run in result.tool_runs:
        assert run.raw.status == "ok", run.raw.error

    by_tool = {run.raw.tool_name: run for run in result.tool_runs}

    assert len(by_tool["pylint"].findings) > 0
    assert all(f.category == FindingCategory.MAINTAINABILITY for f in by_tool["pylint"].findings)

    assert len(by_tool["bandit"].findings) > 0
    assert all(f.category == FindingCategory.SECURITY for f in by_tool["bandit"].findings)

    assert len(by_tool["radon"].findings) > 0
    assert all(f.category == FindingCategory.ARCHITECTURE for f in by_tool["radon"].findings)

    # file_path is relative to the scanned root, not the absolute tmp_path
    all_findings = result.findings
    assert all(not f.file_path or not f.file_path.startswith(str(tmp_path)) for f in all_findings)


def test_pylint_does_not_report_unresolvable_third_party_imports(tmp_path):
    """M5 P2: AIRS runs pylint on the host with no project deps
    installed. `import <third-party>` must NOT produce a false
    'Unable to import' finding — that describes AIRS's environment, not
    the project's code."""
    _write(
        tmp_path,
        "svc.py",
        "import requests  # not installed in the AIRS host env\n"
        "from flask import Flask\n\n\n"
        "def get(url):\n"
        "    unused = 1\n"  # a REAL lint issue, must still be reported
        "    return requests.get(url)\n",
    )
    result = StaticAnalysisOrchestrator().run(tmp_path)
    by_tool = {run.raw.tool_name: run for run in result.tool_runs}
    pylint = by_tool["pylint"]
    assert pylint.raw.status == "ok"
    titles = " ".join(f.title.lower() for f in pylint.findings)
    assert "unable to import" not in titles
    assert "import-error" not in " ".join((f.rule_id or "") for f in pylint.findings)
    # the genuine issue is still caught
    assert any("unused" in f.title.lower() for f in pylint.findings)


def test_orchestrator_tolerates_a_single_broken_adapter(tmp_path, monkeypatch):
    _write(tmp_path, "ok.py", "def f():\n    return 1\n")

    import app.analysis.static.orchestrator as orchestrator_module

    def _boom(self, project_path):
        raise RuntimeError("pylint is not installed on this machine")

    monkeypatch.setattr(orchestrator_module.PylintAdapter, "run", _boom)

    result = StaticAnalysisOrchestrator().run(tmp_path)

    by_tool = {run.raw.tool_name: run for run in result.tool_runs}
    assert by_tool["pylint"].raw.status == "error"
    assert by_tool["bandit"].raw.status == "ok"
    assert by_tool["radon"].raw.status == "ok"


def test_empty_directory_produces_no_findings(tmp_path):
    result = StaticAnalysisOrchestrator().run(tmp_path)
    assert result.files_scanned == 0
    assert result.findings == []
    assert result.lines_scanned == 0


def test_lines_scanned_counts_only_non_blank_source_lines_of_scanned_files(tmp_path):
    # 7 total lines, 3 blank -> 4 non-blank source lines.
    _write(tmp_path, "app.py", "import os\n\n\ndef f():\n    x = 1\n\n    return x\n")
    # Not *.py -> must not contribute to files_scanned or lines_scanned.
    _write(tmp_path, "README.md", "# Not Python\n\nThis should not be counted.\n")
    # A generated/cache file happens to sit alongside real source — since
    # it isn't *.py, the same rglob("*.py") files_scanned already trusts
    # naturally excludes it; nothing extra to filter here.
    _write(tmp_path, "__pycache__/app.cpython-313.pyc", "not real bytecode, just needs to exist\n")

    result = StaticAnalysisOrchestrator().run(tmp_path)

    assert result.files_scanned == 1
    assert result.lines_scanned == 4
