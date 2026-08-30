"""
JavaScript / TypeScript static analysis — hermetic unit tests.

The sandbox `CommandWorkspace` is replaced with a scripted fake, so
these exercise the real adapters (command construction, output parsing,
finding normalization, evidence-state logic) with zero Docker / network.
A separate test module covers one real end-to-end sandbox run.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.analysis.sandbox.command_runner import CommandResult
from app.analysis.static.js_ts import JsTsAnalyzerGroup
from app.analysis.static.orchestrator import StaticAnalysisOrchestrator
from app.analysis.static.outcomes import StaticAnalysisOutcome
from app.models.enums import FindingCategory, Severity


def _cmd(stdout="", stderr="", exit_code=0):
    return CommandResult(command="x", exit_code=exit_code, stdout=stdout, stderr=stderr, duration_ms=10, timed_out=False)


class FakeWorkspace:
    """Answers workspace.run(cmd) from a list of (predicate, CommandResult)."""

    def __init__(self, rules):
        self._rules = rules
        self.calls: list[list[str]] = []

    def run(self, command, timeout_seconds=None):
        self.calls.append(command)
        joined = " ".join(command)
        for predicate, result in self._rules:
            if predicate(joined):
                return result
        return _cmd(exit_code=0)


def _factory(rules):
    @contextmanager
    def _f(component_path):
        yield FakeWorkspace(rules)

    return _f


def _write(tmp_path, name, content):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


# ---------------------------------------------------------------- 1. healthy JS

def test_healthy_js_project_is_analyzed_with_no_fabricated_findings(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/index.js", "export const add = (a, b) => a + b\n")

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: "eslint" in c and "-f json" in c, _cmd(stdout="[]", exit_code=0)),
        (lambda c: "tsc" in c, _cmd(stderr="", exit_code=0)),  # no tsconfig -> NOT_APPLICABLE anyway
    ]
    group = JsTsAnalyzerGroup(workspace_factory=_factory(rules))
    result = group.analyze(tmp_path)

    assert result.language == "JavaScript"
    assert result.files_analyzed == 1
    assert result.lines_analyzed == 1
    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    assert result.findings == []  # nothing fabricated


# ---------------------------------------------------------------- 2. real ESLint issue

def test_js_project_with_real_eslint_finding_surfaces_file_line_severity(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/bad.js", "if (x = 1) {}\n")

    eslint_json = json.dumps(
        [
            {
                "filePath": "/workspace/src/bad.js",
                "messages": [
                    {
                        "ruleId": "no-cond-assign",
                        "severity": 2,
                        "message": "Unexpected assignment within an 'if' statement.",
                        "line": 1,
                        "column": 5,
                    }
                ],
            }
        ]
    )
    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: "eslint" in c and "-f json" in c, _cmd(stdout=eslint_json, exit_code=1)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    assert len(result.findings) == 1
    f = result.findings[0]
    assert f.rule_id == "no-cond-assign"
    assert f.severity == Severity.HIGH
    assert f.category == FindingCategory.CORRECTNESS
    assert f.file_path == "src/bad.js"
    assert f.line_number == 1
    assert f.column_number == 5
    assert f.reference_url and "no-cond-assign" in f.reference_url


def test_eslint_uses_project_config_when_present(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app", "devDependencies": {"eslint": "^8.0.0"}}\n')
    _write(tmp_path, ".eslintrc.json", '{"rules": {}}\n')
    _write(tmp_path, "src/a.js", "const a = 1\n")

    calls_seen = {}

    def _capture(c):
        if "eslint" in c and "-f json" in c:
            calls_seen["cmd"] = c
        return "eslint" in c and "-f json" in c

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (_capture, _cmd(stdout="[]", exit_code=0)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    # project's own eslint, not the pinned AIRS Default download
    assert "--no-install" in calls_seen["cmd"]
    assert "eslint@" not in calls_seen["cmd"]
    tool = result.tool_runs[0].raw
    assert tool.config_label == "project config"


def test_eslint_falls_back_to_airs_default_and_labels_it(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/a.js", "const a = 1\n")

    seen = {}

    def _cap(c):
        if "eslint" in c and "-f json" in c:
            seen["cmd"] = c
        return "eslint" in c and "-f json" in c

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: c.startswith("sh -c"), _cmd(exit_code=0)),  # config write
        (_cap, _cmd(stdout="[]", exit_code=0)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    assert "eslint@" in seen["cmd"]
    assert "--config" in seen["cmd"]
    assert result.tool_runs[0].raw.config_label == "AIRS Default"


# ---------------------------------------------------------------- 4 & 5. TypeScript

def test_typescript_project_runs_tsc(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app", "devDependencies": {"typescript": "^5.0.0"}}\n')
    _write(tmp_path, "tsconfig.json", '{"compilerOptions": {"strict": true}}\n')
    _write(tmp_path, "src/main.ts", "export const n: number = 1\n")

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: "eslint" in c, _cmd(stdout="[]", exit_code=0)),
        (lambda c: "tsc --version" in c, _cmd(stdout="Version 5.4.0", exit_code=0)),
        (lambda c: "tsc --noEmit" in c, _cmd(stdout="", exit_code=0)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    assert result.language == "TypeScript"
    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    tools = {r.raw.tool_name: r.raw for r in result.tool_runs}
    assert tools["tsc"].status == "ok"


def test_typescript_type_error_becomes_a_correctness_finding(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app", "devDependencies": {"typescript": "^5.0.0"}}\n')
    _write(tmp_path, "tsconfig.json", "{}\n")
    _write(tmp_path, "src/main.ts", 'const n: number = "no"\n')

    tsc_out = "src/main.ts(1,7): error TS2322: Type 'string' is not assignable to type 'number'.\n"
    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: "eslint" in c, _cmd(stdout="[]", exit_code=0)),
        (lambda c: "tsc --version" in c, _cmd(stdout="Version 5.4.0", exit_code=0)),
        (lambda c: "tsc --noEmit" in c, _cmd(stdout=tsc_out, exit_code=2)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    tsc_findings = [f for f in result.findings if f.source_tool == "tsc"]
    assert len(tsc_findings) == 1
    f = tsc_findings[0]
    assert f.rule_id == "TS2322"
    assert f.category == FindingCategory.CORRECTNESS
    assert f.severity == Severity.HIGH
    assert f.line_number == 1
    assert f.column_number == 7


def test_pure_js_project_marks_tsc_not_applicable(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/a.js", "const a = 1\n")

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: "eslint" in c, _cmd(stdout="[]", exit_code=0)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    tsc = next(r.raw for r in result.tool_runs if r.raw.tool_name == "tsc")
    assert tsc.status == "not_applicable"
    # a pure-JS project analyzed by ESLint alone is still ANALYZED
    assert result.outcome == StaticAnalysisOutcome.ANALYZED


# ---------------------------------------------------------------- 6. no applicable analyzer / unavailable

def test_eslint_unavailable_is_insufficient_evidence_never_pass(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/a.js", "const a = 1\n")

    rules = [
        (lambda c: "npm install" in c, _cmd(exit_code=0)),
        (lambda c: c.startswith("sh -c"), _cmd(exit_code=0)),
        (lambda c: "eslint" in c and "-f json" in c, _cmd(stderr="npm error could not determine executable to run", exit_code=1)),
    ]
    result = JsTsAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    eslint = next(r.raw for r in result.tool_runs if r.raw.tool_name == "eslint")
    assert eslint.status == "unavailable"
    assert result.outcome == StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE
    assert result.findings == []


def test_sandbox_failure_is_insufficient_evidence_never_pass(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    _write(tmp_path, "src/a.js", "const a = 1\n")

    @contextmanager
    def _boom(component_path):
        raise RuntimeError("docker daemon not reachable")
        yield  # pragma: no cover

    result = JsTsAnalyzerGroup(workspace_factory=_boom).analyze(tmp_path)
    assert result.outcome == StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE
    assert result.findings == []


def test_no_js_files_is_not_applicable(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app"}\n')
    result = JsTsAnalyzerGroup(workspace_factory=_factory([])).analyze(tmp_path)
    assert result.outcome == StaticAnalysisOutcome.NOT_APPLICABLE
    assert result.files_analyzed == 0


# ---------------------------------------------------------------- 3. orchestrator dispatch


class _RecordingGroup:
    def __init__(self):
        self.seen: list[Path] = []

    def analyze(self, component_path, *, language="JavaScript"):
        from app.analysis.static.outcomes import LanguageAnalysisResult

        self.seen.append(component_path)
        return LanguageAnalysisResult(language, 3, 30, [], StaticAnalysisOutcome.ANALYZED)


def test_orchestrator_dispatches_js_to_the_js_group(tmp_path):
    _write(tmp_path, "package.json", '{"name": "app", "dependencies": {"react": "^18"}}\n')
    _write(tmp_path, "vite.config.js", "export default {}\n")
    _write(tmp_path, "src/main.jsx", "import React from 'react'\n")

    js_group = _RecordingGroup()
    orch = StaticAnalysisOrchestrator(groups={"JavaScript": js_group, "TypeScript": js_group})
    result = orch.run(tmp_path)

    assert js_group.seen == [tmp_path]
    assert result.files_scanned == 3
    assert result.languages[0].outcome == StaticAnalysisOutcome.ANALYZED


def test_orchestrator_records_unsupported_language_without_a_group(tmp_path):
    _write(tmp_path, "main.go", "package main\nfunc main() {}\n")
    result = StaticAnalysisOrchestrator(groups={}).run(tmp_path)
    assert result.languages[0].outcome == StaticAnalysisOutcome.UNSUPPORTED
    assert result.findings == []


def test_orchestrator_multi_component_analyzes_each_language(tmp_path):
    # a JS frontend + a Python backend
    _write(tmp_path, "frontend/package.json", '{"name": "fe"}\n')
    _write(tmp_path, "frontend/src/a.js", "const a = 1\n")
    _write(tmp_path, "backend/requirements.txt", "flask\n")
    _write(tmp_path, "backend/app.py", "x = 1\n")

    class _Profile:
        class _C:
            def __init__(self, lang, root):
                self.primary_language = lang
                self.root_path = root

        components = [_C("JavaScript", "frontend"), _C("Python", "backend")]

    js_group = _RecordingGroup()
    from app.analysis.static.orchestrator import PythonAnalyzerGroup

    orch = StaticAnalysisOrchestrator(groups={"JavaScript": js_group, "Python": PythonAnalyzerGroup()})
    result = orch.run(tmp_path, _Profile())

    langs = {lang.language for lang in result.languages}
    assert langs == {"JavaScript", "Python"}
    assert js_group.seen == [tmp_path / "frontend"]
