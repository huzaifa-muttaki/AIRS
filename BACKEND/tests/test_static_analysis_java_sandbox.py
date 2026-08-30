"""
Real end-to-end runs of the Java analyzer group inside an actual sandbox
container (no mocks). Skipped automatically when Docker or the Maven
image is unavailable. These are slow (Maven downloads plugins on first
run) — deliberately kept to a minimum.
"""

from __future__ import annotations

import pytest

from app.analysis.static.outcomes import StaticAnalysisOutcome
from app.models.enums import FindingCategory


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


_POM = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.airs.test</groupId>
  <artifactId>hello</artifactId>
  <version>1.0.0</version>
  <properties>
    <maven.compiler.source>17</maven.compiler.source>
    <maven.compiler.target>17</maven.compiler.target>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
</project>
"""


def test_real_maven_healthy_project_compiles_and_is_analyzed(tmp_path):
    from app.analysis.static.java import JavaAnalyzerGroup

    _write(tmp_path, "pom.xml", _POM)
    _write(
        tmp_path,
        "src/main/java/com/airs/test/App.java",
        "package com.airs.test;\n\npublic class App {\n    public static void main(String[] args) {\n        System.out.println(\"hi\");\n    }\n}\n",
    )

    result = JavaAnalyzerGroup().analyze(tmp_path)

    assert result.language == "Java"
    assert result.files_analyzed == 1
    assert result.lines_analyzed == 6
    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    tools = {r.raw.tool_name: r.raw for r in result.tool_runs}
    assert tools["java-compile"].status == "ok", tools["java-compile"].error
    assert tools["java-compile"].raw_output["compileSucceeded"] is True
    assert tools["checkstyle"].status == "not_applicable"
    assert tools["pmd"].status == "not_applicable"
    assert tools["spotbugs"].status == "not_applicable"
    assert result.findings == []


def test_real_maven_compilation_failure_is_recorded_not_a_fake_pass(tmp_path):
    from app.analysis.static.java import JavaAnalyzerGroup

    _write(tmp_path, "pom.xml", _POM)
    _write(
        tmp_path,
        "src/main/java/com/airs/test/Broken.java",
        "package com.airs.test;\n\npublic class Broken {\n    int x = ;\n}\n",
    )

    result = JavaAnalyzerGroup().analyze(tmp_path)

    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    assert compile_run.raw.status == "ok"  # the analyzer ran
    assert compile_run.raw.raw_output["compileSucceeded"] is False
    ce = [f for f in result.findings if f.source_tool == "javac"]
    assert len(ce) >= 1
    assert ce[0].category == FindingCategory.CORRECTNESS
    assert "Broken.java" in (ce[0].file_path or "")
