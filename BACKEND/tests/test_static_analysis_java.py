"""
Java static analysis — hermetic unit tests. The sandbox `CommandWorkspace`
is a scripted fake; a separate module covers one real end-to-end run.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from app.analysis.sandbox.command_runner import CommandResult
from app.analysis.static.java import JavaAnalyzerGroup
from app.analysis.static.orchestrator import StaticAnalysisOrchestrator
from app.analysis.static.outcomes import LanguageAnalysisResult, StaticAnalysisOutcome
from app.models.enums import FindingCategory, Severity


def _cmd(stdout="", stderr="", exit_code=0):
    return CommandResult(command="x", exit_code=exit_code, stdout=stdout, stderr=stderr, duration_ms=10, timed_out=False)


class FakeWorkspace:
    def __init__(self, rules, files=None):
        self._rules = rules
        self._files = files or {}
        self.calls: list[list[str]] = []

    def run(self, command, timeout_seconds=None):
        self.calls.append(command)
        if command[:1] == ["cat"]:
            path = command[1]
            return _cmd(stdout=self._files[path], exit_code=0) if path in self._files else _cmd(exit_code=1, stderr="No such file")
        joined = " ".join(command)
        for predicate, result in self._rules:
            if predicate(joined):
                return result
        return _cmd(exit_code=0)


def _factory(rules, files=None):
    @contextmanager
    def _f(component_path):
        yield FakeWorkspace(rules, files)

    return _f


def _write(tmp_path, name, content=""):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


_POM_PLAIN = "<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>a</artifactId><version>1</version></project>\n"


def _pom_with(*plugins):
    body = "".join(f"<plugin><artifactId>{p}</artifactId></plugin>" for p in plugins)
    return f"<project><build><plugins>{body}</plugins></build></project>\n"


# ---------------------------------------------------------------- 1. healthy Maven

def test_healthy_maven_java_project_compiles_and_is_analyzed(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/com/x/App.java", "package com.x;\npublic class App {\n  public static void main(String[] a) {}\n}\n")

    rules = [(lambda c: "mvn -B -ntp compile" in c, _cmd(stdout="BUILD SUCCESS", exit_code=0))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    assert result.language == "Java"
    assert result.files_analyzed == 1
    assert result.lines_analyzed == 4
    assert result.outcome == StaticAnalysisOutcome.ANALYZED
    tools = {r.raw.tool_name: r.raw for r in result.tool_runs}
    assert tools["java-compile"].status == "ok"
    assert tools["checkstyle"].status == "not_applicable"
    assert tools["pmd"].status == "not_applicable"
    assert tools["spotbugs"].status == "not_applicable"
    assert result.findings == []


# ---------------------------------------------------------------- 2/3/4. plugin findings

def test_maven_checkstyle_finding_is_normalized(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("maven-checkstyle-plugin"))
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    report = (
        '<?xml version="1.0"?><checkstyle version="10">'
        '<file name="/workspace/src/main/java/A.java">'
        '<error line="1" column="7" severity="warning" message="Missing a Javadoc comment." '
        'source="com.puppycrawl.tools.checkstyle.checks.javadoc.JavadocTypeCheck"/>'
        "</file></checkstyle>"
    )
    rules = [
        (lambda c: "compile" in c, _cmd(exit_code=0, stdout="BUILD SUCCESS")),
        (lambda c: "checkstyle:checkstyle" in c, _cmd(exit_code=0)),
    ]
    files = {"target/checkstyle-result.xml": report}
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules, files)).analyze(tmp_path)

    cs = [f for f in result.findings if f.source_tool == "checkstyle"]
    assert len(cs) == 1
    assert cs[0].category == FindingCategory.STYLE
    assert cs[0].file_path == "src/main/java/A.java"
    assert cs[0].line_number == 1
    assert cs[0].column_number == 7
    assert cs[0].rule_id == "JavadocType"
    assert result.outcome == StaticAnalysisOutcome.ANALYZED


def test_maven_pmd_finding_uses_priority_ruleset_and_reference(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("maven-pmd-plugin"))
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    report = (
        '<?xml version="1.0"?><pmd version="7">'
        '<file name="/workspace/src/main/java/A.java">'
        '<violation beginline="1" endline="1" begincolumn="1" endcolumn="9" rule="EmptyCatchBlock" '
        'ruleset="Error Prone" priority="2" externalInfoUrl="https://pmd.example/empty">Avoid empty catch blocks</violation>'
        "</file></pmd>"
    )
    rules = [
        (lambda c: "compile" in c, _cmd(exit_code=0, stdout="BUILD SUCCESS")),
        (lambda c: "pmd:pmd" in c, _cmd(exit_code=0)),
    ]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules, {"target/pmd.xml": report})).analyze(tmp_path)

    pmd = [f for f in result.findings if f.source_tool == "pmd"]
    assert len(pmd) == 1
    assert pmd[0].severity == Severity.HIGH  # priority 2
    assert pmd[0].category == FindingCategory.CORRECTNESS  # "Error Prone"
    assert pmd[0].rule_id == "EmptyCatchBlock"
    assert pmd[0].reference_url == "https://pmd.example/empty"
    assert pmd[0].line_number == 1


def test_maven_spotbugs_security_finding_is_categorized_security(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("spotbugs-maven-plugin"))
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    report = (
        '<?xml version="1.0"?><BugCollection>'
        "<Project><SrcDir>/workspace/src/main/java</SrcDir></Project>"
        '<BugInstance type="PREDICTABLE_RANDOM" priority="1" rank="4" category="SECURITY">'
        "<ShortMessage>Predictable random</ShortMessage><LongMessage>Use SecureRandom</LongMessage>"
        '<SourceLine sourcepath="A.java" start="1" end="1"/>'
        "</BugInstance></BugCollection>"
    )
    rules = [
        (lambda c: "compile" in c, _cmd(exit_code=0, stdout="BUILD SUCCESS")),
        (lambda c: "spotbugs:spotbugs" in c, _cmd(exit_code=0)),
    ]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules, {"target/spotbugsXml.xml": report})).analyze(tmp_path)

    sb = [f for f in result.findings if f.source_tool == "spotbugs"]
    assert len(sb) == 1
    assert sb[0].category == FindingCategory.SECURITY
    assert sb[0].severity == Severity.HIGH  # rank 4
    assert sb[0].rule_id == "PREDICTABLE_RANDOM"
    assert sb[0].file_path == "src/main/java/A.java"


# ---------------------------------------------------------------- 5. compile failure

def test_maven_compile_failure_is_recorded_not_a_fake_pass(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/Bad.java", "class Bad { int x = ; }\n")

    mvn_out = "[ERROR] /workspace/src/main/java/Bad.java:[1,20] illegal start of expression\n[ERROR] BUILD FAILURE\n"
    rules = [(lambda c: "compile" in c, _cmd(stdout=mvn_out, exit_code=1))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    assert compile_run.raw.status == "ok"  # the analyzer ran; the code failed to compile
    assert compile_run.raw.raw_output["compileSucceeded"] is False
    ce = [f for f in result.findings if f.source_tool == "javac"]
    assert len(ce) == 1
    assert ce[0].category == FindingCategory.CORRECTNESS
    assert ce[0].severity == Severity.HIGH
    assert ce[0].file_path == "src/main/java/Bad.java"
    assert ce[0].line_number == 1
    # SpotBugs (not configured) stays NOT_APPLICABLE; outcome is ANALYZED (compile ran and produced evidence)
    assert result.outcome == StaticAnalysisOutcome.ANALYZED


def test_spotbugs_configured_but_compile_failed_is_unavailable_not_pass(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("spotbugs-maven-plugin"))
    _write(tmp_path, "src/main/java/Bad.java", "class Bad { ; }\n")
    rules = [(lambda c: "compile" in c, _cmd(stdout="[ERROR] /workspace/src/main/java/Bad.java:[1,12] error\n", exit_code=1))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)

    sb = next(r for r in result.tool_runs if r.raw.tool_name == "spotbugs")
    assert sb.raw.status == "unavailable"
    assert "compiled bytecode" in sb.raw.error


# ---------------------------------------------------------------- 6/7/8/9. n-a / unavailable

def test_no_configured_analyzers_stays_not_applicable_each(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    rules = [(lambda c: "compile" in c, _cmd(exit_code=0))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    statuses = {r.raw.tool_name: r.raw.status for r in result.tool_runs}
    assert statuses["checkstyle"] == "not_applicable"
    assert statuses["pmd"] == "not_applicable"
    assert statuses["spotbugs"] == "not_applicable"


def test_checkstyle_configured_but_no_report_is_execution_error_not_pass(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("maven-checkstyle-plugin"))
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    rules = [
        (lambda c: "compile" in c, _cmd(exit_code=0)),
        (lambda c: "checkstyle" in c, _cmd(exit_code=1, stderr="Unable to find configuration file")),
    ]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    cs = next(r for r in result.tool_runs if r.raw.tool_name == "checkstyle")
    assert cs.raw.status == "error"
    # compile ok + checkstyle errored -> PARTIAL
    assert result.outcome == StaticAnalysisOutcome.PARTIAL


# ---------------------------------------------------------------- 10/11/12. Gradle

def test_healthy_gradle_project_with_wrapper_compiles(tmp_path):
    _write(tmp_path, "build.gradle", "plugins { id 'java' }\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    rules = [(lambda c: "./gradlew compileJava" in c, _cmd(exit_code=0, stdout="BUILD SUCCESSFUL"))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    assert compile_run.raw.status == "ok"
    assert compile_run.raw.raw_output["buildTool"] == "gradle"
    assert result.outcome == StaticAnalysisOutcome.ANALYZED


def test_gradle_compile_failure_is_recorded(tmp_path):
    _write(tmp_path, "build.gradle", "plugins { id 'java' }\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(tmp_path, "src/main/java/Bad.java", "class Bad {\n")
    gradle_out = "/workspace/src/main/java/Bad.java:1: error: reached end of file while parsing\nBUILD FAILED\n"
    rules = [(lambda c: "compileJava" in c, _cmd(stdout=gradle_out, exit_code=1))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    assert compile_run.raw.raw_output["compileSucceeded"] is False
    assert any(f.source_tool == "javac" and f.line_number == 1 for f in result.findings)


def test_gradle_without_wrapper_is_unavailable_never_pass(tmp_path):
    _write(tmp_path, "build.gradle", "plugins { id 'java' }\n")
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    result = JavaAnalyzerGroup(workspace_factory=_factory([])).analyze(tmp_path)
    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    assert compile_run.raw.status == "unavailable"
    assert "wrapper" in compile_run.raw.error
    assert result.outcome == StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE


# ---------------------------------------------------------------- M3-H: Gradle failure evidence


def test_gradle_toolchain_failure_is_captured_even_without_javac_error(tmp_path):
    """A toolchain mismatch produces no `error:` line — M3-H must still
    surface the failing task and Gradle's own 'what went wrong'."""
    _write(tmp_path, "build.gradle", "java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    gradle_out = (
        "> Task :compileJava FAILED\n"
        "FAILURE: Build failed with an exception.\n"
        "* What went wrong:\n"
        "  Could not resolve all dependencies for configuration ':compileClasspath'.\n"
        "  > No matching toolchain could be found for JavaLanguageVersion.of(21)\n"
        "BUILD FAILED in 3s\n"
    )
    rules = [(lambda c: "compileJava" in c, _cmd(stdout=gradle_out, exit_code=1))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    ro = compile_run.raw.raw_output
    assert ro["compileSucceeded"] is False
    assert ro["failedTask"] == ":compileJava"
    assert "Could not resolve all dependencies" in ro["likelyCause"]
    assert "No matching toolchain" in ro["detail"]
    f = next(f for f in result.findings if f.rule_id == "build-failed")
    assert "task :compileJava" in f.title
    assert "Could not resolve" in f.description


def test_gradle_cannot_find_symbol_failure_names_the_cause(tmp_path):
    _write(tmp_path, "build.gradle", "plugins { id 'java' }\n")
    _write(tmp_path, "gradlew", "#!/usr/bin/env sh\n")
    _write(tmp_path, "src/main/java/A.java", "class A { void m() { Foo x; } }\n")
    gradle_out = (
        "> Task :compileJava FAILED\n"
        "/workspace/src/main/java/A.java:1: error: cannot find symbol\n"
        "class A { void m() { Foo x; } }\n"
        "FAILURE: Build failed with an exception.\n"
        "BUILD FAILED in 2s\n"
    )
    rules = [(lambda c: "compileJava" in c, _cmd(stdout=gradle_out, exit_code=1))]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules)).analyze(tmp_path)
    compile_run = next(r for r in result.tool_runs if r.raw.tool_name == "java-compile")
    # javac error line still parses into a located finding
    assert any(f.line_number == 1 and f.rule_id == "compile-error" for f in result.findings)
    assert compile_run.raw.raw_output["failedTask"] == ":compileJava"


# ---------------------------------------------------------------- 13/14/15. source counting

def test_java_source_counting_excludes_build_output(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/com/x/A.java", "package com.x;\n\npublic class A {\n  int f() { return 1; }\n}\n")
    _write(tmp_path, "src/test/java/com/x/ATest.java", "class ATest {}\n")
    _write(tmp_path, "target/generated-sources/G.java", "class G {}\n")  # must be excluded
    _write(tmp_path, "build/classes/B.java", "class B {}\n")  # must be excluded

    from app.analysis.static.source_count import JAVA_EXTENSIONS, count_source

    files, lines = count_source(tmp_path, JAVA_EXTENSIONS)
    assert files == 2  # A.java + ATest.java, not target/ or build/
    assert lines == 4 + 1  # A.java has 4 non-blank lines (line 2 is blank), ATest.java has 1


# ---------------------------------------------------------------- 16/17/18. orchestrator


class _RecordingGroup:
    def __init__(self, lang):
        self.lang = lang
        self.seen: list[Path] = []

    def analyze(self, component_path, *, language=None):
        self.seen.append(component_path)
        return LanguageAnalysisResult(self.lang, 2, 20, [], StaticAnalysisOutcome.ANALYZED)


def test_orchestrator_dispatches_java_to_the_java_group(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    jg = _RecordingGroup("Java")
    result = StaticAnalysisOrchestrator(groups={"Java": jg}).run(tmp_path)
    assert jg.seen == [tmp_path]
    assert result.languages[0].language == "Java"


def test_orchestrator_multi_component_java_backend_plus_js_frontend(tmp_path):
    _write(tmp_path, "backend/pom.xml", _POM_PLAIN)
    _write(tmp_path, "backend/src/main/java/A.java", "class A {}\n")
    _write(tmp_path, "frontend/package.json", '{"name":"fe"}\n')
    _write(tmp_path, "frontend/src/a.js", "const a = 1\n")

    class _Profile:
        class _C:
            def __init__(self, lang, root):
                self.primary_language = lang
                self.root_path = root

        components = [_C("Java", "backend"), _C("JavaScript", "frontend")]

    jg, jsg = _RecordingGroup("Java"), _RecordingGroup("JavaScript")
    result = StaticAnalysisOrchestrator(groups={"Java": jg, "JavaScript": jsg}).run(tmp_path, _Profile())

    assert jg.seen == [tmp_path / "backend"]
    assert jsg.seen == [tmp_path / "frontend"]
    assert {L.language for L in result.languages} == {"Java", "JavaScript"}


def test_unsupported_language_still_unsupported_after_java_added(tmp_path):
    _write(tmp_path, "main.rb", "puts 'hi'\n")
    result = StaticAnalysisOrchestrator(groups={}).run(tmp_path)
    assert result.languages[0].outcome == StaticAnalysisOutcome.UNSUPPORTED


# ---------------------------------------------------------------- 19-22. evidence states

def test_evidence_partial_when_one_analyzer_ok_one_unavailable(tmp_path):
    _write(tmp_path, "pom.xml", _pom_with("maven-checkstyle-plugin", "spotbugs-maven-plugin"))
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")
    cs_report = '<?xml version="1.0"?><checkstyle><file name="A.java"></file></checkstyle>'
    rules = [
        (lambda c: "compile" in c, _cmd(stdout="[ERROR] /workspace/src/main/java/A.java:[1,1] boom\n", exit_code=1)),  # compile fails
        (lambda c: "checkstyle" in c, _cmd(exit_code=0)),
    ]
    result = JavaAnalyzerGroup(workspace_factory=_factory(rules, {"target/checkstyle-result.xml": cs_report})).analyze(tmp_path)
    statuses = {r.raw.tool_name: r.raw.status for r in result.tool_runs}
    assert statuses["java-compile"] == "ok"
    assert statuses["checkstyle"] == "ok"
    assert statuses["spotbugs"] == "unavailable"  # compile failed
    assert result.outcome == StaticAnalysisOutcome.PARTIAL


def test_evidence_insufficient_when_sandbox_dies(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    _write(tmp_path, "src/main/java/A.java", "class A {}\n")

    @contextmanager
    def _boom(component_path):
        raise RuntimeError("docker unreachable")
        yield

    result = JavaAnalyzerGroup(workspace_factory=_boom).analyze(tmp_path)
    assert result.outcome == StaticAnalysisOutcome.INSUFFICIENT_EVIDENCE
    assert result.findings == []


def test_evidence_not_applicable_when_no_java_source(tmp_path):
    _write(tmp_path, "pom.xml", _POM_PLAIN)
    result = JavaAnalyzerGroup(workspace_factory=_factory([])).analyze(tmp_path)
    assert result.outcome == StaticAnalysisOutcome.NOT_APPLICABLE
