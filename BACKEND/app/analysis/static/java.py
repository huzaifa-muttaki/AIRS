"""
Java static analysis — a sibling of app/analysis/static/js_ts.py. Runs
inside a disposable, isolated `CommandWorkspace` (same guarantees as the
deployment `build.build` check: non-root, no AIRS secrets, network for
Maven/Gradle downloads only). Never touches the host and never writes
back to the uploaded project.

Analyzers, in order:
  * compile   — `mvn compile` / `./gradlew compileJava`. Always runs
    (there are .java files). A compilation failure is recorded with its
    real javac diagnostics — never "static analysis succeeded". The
    result is reusable by the deployment `build.build` check
    (build.py::_reuse_java_compile), the same evidence-reuse pattern
    used for tsc.
  * Checkstyle / PMD / SpotBugs — run ONLY when the project already
    declares the plugin in its pom.xml / build.gradle. Not declared ->
    NOT_APPLICABLE (never a fabricated PASS, never an imposed AIRS
    style policy). SpotBugs additionally needs a successful compile.

Every not-run reason is an explicit AnalyzerStatus — UNAVAILABLE /
EXECUTION_ERROR / NOT_APPLICABLE — never silently a pass.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from app.analysis.static.base import AnalyzerStatus, FindingData, RawToolOutput
from app.analysis.static.js_ts import _relativize
from app.analysis.static.outcomes import (
    LanguageAnalysisResult,
    StaticAnalysisOutcome,
    ToolRunResult,
    compute_outcome,
)
from app.analysis.static.source_count import JAVA_EXTENSIONS, count_source
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

_BUILD_TIMEOUT = settings.deployment_validation_build_timeout_seconds

# Maven: `[ERROR] /path/Foo.java:[12,34] message`
_MVN_ERROR = re.compile(r"\[ERROR\]\s+(?P<file>/[^\s:\[]+\.java):\[(?P<line>\d+),(?P<col>\d+)\]\s+(?P<msg>.*)")
# javac / Gradle: `/path/Foo.java:12: error: message`
_JAVAC_ERROR = re.compile(r"(?P<file>/?[^\s:]+\.java):(?P<line>\d+):\s+error:\s+(?P<msg>.*)")


# M3-H — Gradle / Maven build-failure vocabulary. `error:` (javac) is
# only one of many ways a build fails; a toolchain mismatch, an
# unresolved dependency, or a bad build script produce none of it.
_BUILD_FAILURE_MARKERS = (
    "error:",
    "ERROR",
    "FAILURE:",
    "BUILD FAILED",
    "What went wrong:",
    "Execution failed for task",
    "> Task :",
    " FAILED",
    "Could not resolve",
    "Could not find",
    "Could not determine",
    "No matching toolchain",
    "No compatible toolchains",
    "cannot find symbol",
    "Caused by:",
    "Compilation failed",
    "package does not exist",
)
_GRADLE_TASK_RE = re.compile(r"(?:Execution failed for task|> Task) '?(:[\w:-]+)'?")
_GRADLE_CAUSE_RE = re.compile(r"\* What went wrong:\s*\n\s*(.+)")


def _extract_build_failure(out: str, build_tool: str) -> dict:
    """A compact, faithful failure summary — the failing task, a
    one-line 'what went wrong' when Gradle states one, and the tail of
    the relevant lines. Never invents a cause the output doesn't carry."""
    lines = out.splitlines()
    detail_lines = [ln for ln in lines if any(m in ln for m in _BUILD_FAILURE_MARKERS)]
    task_m = _GRADLE_TASK_RE.search(out)
    cause_m = _GRADLE_CAUSE_RE.search(out)
    cause = cause_m.group(1).strip() if cause_m else None
    if cause is None:
        for ln in detail_lines:
            if "cannot find symbol" in ln or "package does not exist" in ln:
                cause = ln.strip()
                break
    return {
        "task": task_m.group(1) if task_m else None,
        "cause": cause,
        "detail": "\n".join(detail_lines[-15:])[:4000],
    }


def _detect_build_tool(component_path: Path) -> str | None:
    if (component_path / "pom.xml").is_file():
        return "maven"
    if (component_path / "build.gradle").is_file() or (component_path / "build.gradle.kts").is_file():
        return "gradle"
    return None


def _build_file_text(component_path: Path, build_tool: str) -> str:
    names = ("pom.xml",) if build_tool == "maven" else ("build.gradle", "build.gradle.kts")
    for n in names:
        p = component_path / n
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return ""
    return ""


# Plugin/dependency markers that mean "the project already uses this analyzer".
_PLUGIN_MARKERS = {
    "maven": {
        "checkstyle": ("maven-checkstyle-plugin",),
        "pmd": ("maven-pmd-plugin",),
        "spotbugs": ("spotbugs-maven-plugin",),
    },
    "gradle": {
        "checkstyle": ("checkstyle",),
        "pmd": ("pmd",),
        "spotbugs": ("com.github.spotbugs", "spotbugs"),
    },
}


def _project_declares(component_path: Path, build_tool: str, tool: str) -> bool:
    text = _build_file_text(component_path, build_tool)
    if not text:
        return False
    markers = _PLUGIN_MARKERS[build_tool][tool]
    if build_tool == "maven":
        return any(m in text for m in markers)
    # Gradle: require the plugin to be applied, not just the word to appear.
    for m in markers:
        if re.search(rf"""(id\s*[('"]\s*{re.escape(m)}\b|apply\s+plugin:\s*['"]{re.escape(m)}['"])""", text):
            return True
    return False


def _has_gradle_wrapper(component_path: Path) -> bool:
    return (component_path / "gradlew").is_file()


def _cat(ws, path: str) -> str | None:
    r = ws.run(["cat", path])
    if r.exit_code == 0:
        return r.stdout
    return None


@contextmanager
def _default_java_workspace(component_path: Path):
    from app.analysis.sandbox.command_runner import CommandWorkspace, image_for_language

    with CommandWorkspace(image_for_language("Java"), component_path) as ws:
        yield ws


# --------------------------------------------------------------------- compile


class JavaCompileAdapter:
    tool_name = "java-compile"

    def run(self, ws, component_path: Path, build_tool: str) -> RawToolOutput:
        if build_tool == "gradle" and not _has_gradle_wrapper(component_path):
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.UNAVAILABLE.value,
                raw_output={"buildTool": "gradle", "compileSucceeded": False},
                duration_ms=0,
                error="no Gradle wrapper (./gradlew) — AIRS does not assume a system Gradle install",
                config_label="gradle wrapper missing",
            )

        if build_tool == "maven":
            cmd = ["mvn", "-B", "-ntp", "compile"]
            label = "mvn compile"
        else:
            cmd = ["./gradlew", "compileJava", "--no-daemon", "--console=plain"]
            label = "./gradlew compileJava"

        r = ws.run(cmd, timeout_seconds=_BUILD_TIMEOUT)
        if r.timed_out:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.EXECUTION_ERROR.value,
                raw_output={"buildTool": build_tool, "compileSucceeded": False},
                duration_ms=r.duration_ms,
                error="compilation timed out",
                config_label=label,
            )
        if r.exit_code is None:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.EXECUTION_ERROR.value,
                raw_output={"buildTool": build_tool, "compileSucceeded": False, "stderr": (r.stderr or "")[:4000]},
                duration_ms=r.duration_ms,
                error=f"{build_tool} could not be executed in the sandbox",
                config_label=label,
            )

        out = f"{r.stdout}\n{r.stderr}"
        errors = [m.groupdict() for m in _MVN_ERROR.finditer(out)]
        if not errors:
            errors = [m.groupdict() for m in _JAVAC_ERROR.finditer(out)]

        if r.exit_code == 0:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.OK.value,
                raw_output={"buildTool": build_tool, "compileSucceeded": True, "errors": []},
                duration_ms=r.duration_ms,
                config_label=label,
            )

        # exit != 0 — a real compilation / build-config failure. Recorded,
        # not hidden. compileSucceeded=False so build.build can reuse it.
        # M3-H: capture Gradle's own failure vocabulary, not just javac's
        # "error:" — a toolchain/dependency/config failure has none of the
        # latter but is exactly what the user needs to see.
        failure = _extract_build_failure(out, build_tool)
        return RawToolOutput(
            tool_name=self.tool_name,
            status=AnalyzerStatus.OK.value,
            raw_output={
                "buildTool": build_tool,
                "compileSucceeded": False,
                "errors": errors,
                "exitCode": r.exit_code,
                "failedTask": failure["task"],
                "likelyCause": failure["cause"],
                "detail": failure["detail"],
            },
            duration_ms=r.duration_ms,
            error=f"{label} failed (exit {r.exit_code})",
            config_label=label,
        )

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if not raw.ran:
            return []
        ro = raw.raw_output or {}
        findings: list[FindingData] = []
        for e in ro.get("errors", []):
            findings.append(
                FindingData(
                    severity=Severity.HIGH,
                    category=FindingCategory.CORRECTNESS,
                    title=f"Compilation error: {e.get('msg', '').strip()}"[:480],
                    description=e.get("msg", "").strip(),
                    source_tool="javac",
                    rule_id="compile-error",
                    file_path=e.get("file"),
                    line_number=int(e["line"]) if e.get("line") else None,
                    column_number=int(e["col"]) if e.get("col") else None,
                    effort=Effort.MEDIUM,
                )
            )
        if not findings and ro.get("compileSucceeded") is False:
            task = ro.get("failedTask")
            cause = ro.get("likelyCause")
            title = "Build failed" + (f" — task {task}" if task else "")
            desc_parts = []
            if cause:
                desc_parts.append(f"Likely cause: {cause}")
            desc_parts.append((ro.get("detail") or f"{raw.config_label} exited non-zero.").strip())
            findings.append(
                FindingData(
                    severity=Severity.HIGH,
                    category=FindingCategory.CORRECTNESS,
                    title=title[:480],
                    description="\n\n".join(desc_parts)[:2000],
                    source_tool=ro.get("buildTool") or "javac",
                    rule_id="build-failed",
                    effort=Effort.MEDIUM,
                )
            )
        return findings


# --------------------------------------------------------------- plugin analyzers


class _JavaReportAdapter:
    """Common flow: applicable? -> run goal -> read XML report -> parse."""

    tool_name: str
    _tool_key: str

    def _goal(self, build_tool: str) -> list[str]: ...

    def _report_paths(self, build_tool: str) -> tuple[str, ...]: ...

    def _parse(self, xml_text: str) -> list[FindingData]: ...

    def run(self, ws, component_path: Path, build_tool: str, *, compiled_ok: bool) -> tuple[RawToolOutput, list[FindingData]]:
        if not _project_declares(component_path, build_tool, self._tool_key):
            return (
                RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.NOT_APPLICABLE.value,
                    raw_output={},
                    duration_ms=0,
                    error=f"the project does not configure {self.tool_name} in its {build_tool} build",
                ),
                [],
            )
        if self._tool_key == "spotbugs" and not compiled_ok:
            return (
                RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.UNAVAILABLE.value,
                    raw_output={},
                    duration_ms=0,
                    error="SpotBugs analyses compiled bytecode, and compilation did not succeed",
                ),
                [],
            )

        r = ws.run(self._goal(build_tool), timeout_seconds=_BUILD_TIMEOUT)
        if r.timed_out:
            return (
                RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.EXECUTION_ERROR.value,
                    raw_output={},
                    duration_ms=r.duration_ms,
                    error=f"{self.tool_name} timed out",
                    config_label="project config",
                ),
                [],
            )

        xml_text = None
        for path in self._report_paths(build_tool):
            xml_text = _cat(ws, path)
            if xml_text:
                break

        if not xml_text:
            return (
                RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.EXECUTION_ERROR.value,
                    raw_output={"exitCode": r.exit_code, "stderr": (r.stderr or "")[:4000]},
                    duration_ms=r.duration_ms,
                    error=f"{self.tool_name} produced no report (goal exit {r.exit_code})",
                    config_label="project config",
                ),
                [],
            )

        try:
            findings = self._parse(xml_text)
        except ET.ParseError as exc:
            return (
                RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.EXECUTION_ERROR.value,
                    raw_output={"parseError": str(exc)},
                    duration_ms=r.duration_ms,
                    error=f"could not parse the {self.tool_name} report",
                    config_label="project config",
                ),
                [],
            )

        return (
            RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.OK.value,
                raw_output={"findingCount": len(findings)},
                duration_ms=r.duration_ms,
                config_label="project config",
            ),
            findings,
        )


_CHECKSTYLE_SEVERITY = {"error": Severity.MEDIUM, "warning": Severity.LOW, "info": Severity.LOW, "ignore": Severity.LOW}


class CheckstyleAdapter(_JavaReportAdapter):
    tool_name = "checkstyle"
    _tool_key = "checkstyle"

    def _goal(self, build_tool):
        if build_tool == "maven":
            return ["mvn", "-B", "-ntp", "checkstyle:checkstyle"]
        return ["./gradlew", "checkstyleMain", "--no-daemon", "--console=plain", "--continue"]

    def _report_paths(self, build_tool):
        if build_tool == "maven":
            return ("target/checkstyle-result.xml",)
        return ("build/reports/checkstyle/main.xml",)

    def _parse(self, xml_text):
        root = ET.fromstring(xml_text)
        out: list[FindingData] = []
        for file_el in root.findall("file"):
            fname = file_el.get("name", "")
            for err in file_el.findall("error"):
                source = err.get("source", "") or ""
                rule = source.rsplit(".", 1)[-1].removesuffix("Check") or None
                out.append(
                    FindingData(
                        severity=_CHECKSTYLE_SEVERITY.get(err.get("severity", "info"), Severity.LOW),
                        category=FindingCategory.STYLE,
                        title=(err.get("message") or "Checkstyle finding")[:480],
                        description=err.get("message") or "",
                        source_tool=self.tool_name,
                        rule_id=rule,
                        file_path=fname or None,
                        line_number=int(err.get("line")) if err.get("line") else None,
                        column_number=int(err.get("column")) if err.get("column") else None,
                        effort=Effort.SMALL,
                    )
                )
        return out


_PMD_PRIORITY = {"1": Severity.HIGH, "2": Severity.HIGH, "3": Severity.MEDIUM, "4": Severity.LOW, "5": Severity.LOW}
_PMD_RULESET_CATEGORY = {
    "security": FindingCategory.SECURITY,
    "error prone": FindingCategory.CORRECTNESS,
    "multithreading": FindingCategory.CORRECTNESS,
    "design": FindingCategory.MAINTAINABILITY,
    "performance": FindingCategory.MAINTAINABILITY,
}


class PmdAdapter(_JavaReportAdapter):
    tool_name = "pmd"
    _tool_key = "pmd"

    def _goal(self, build_tool):
        if build_tool == "maven":
            return ["mvn", "-B", "-ntp", "pmd:pmd"]
        return ["./gradlew", "pmdMain", "--no-daemon", "--console=plain", "--continue"]

    def _report_paths(self, build_tool):
        if build_tool == "maven":
            return ("target/pmd.xml",)
        return ("build/reports/pmd/main.xml",)

    def _parse(self, xml_text):
        root = ET.fromstring(xml_text)
        # PMD namespaces its root in newer versions; strip it.
        tag = lambda el: el.tag.rsplit("}", 1)[-1]
        out: list[FindingData] = []
        for file_el in root:
            if tag(file_el) != "file":
                continue
            fname = file_el.get("name", "")
            for v in file_el:
                if tag(v) != "violation":
                    continue
                ruleset = (v.get("ruleset") or "").strip().lower()
                out.append(
                    FindingData(
                        severity=_PMD_PRIORITY.get(v.get("priority", "3"), Severity.MEDIUM),
                        category=_PMD_RULESET_CATEGORY.get(ruleset, FindingCategory.STYLE),
                        title=f"{v.get('rule', 'PMD')}: {(v.text or '').strip()}"[:480],
                        description=(v.text or "").strip(),
                        source_tool=self.tool_name,
                        rule_id=v.get("rule") or None,
                        file_path=fname or None,
                        line_number=int(v.get("beginline")) if v.get("beginline") else None,
                        column_number=int(v.get("begincolumn")) if v.get("begincolumn") else None,
                        reference_url=v.get("externalInfoUrl") or None,
                        effort=Effort.SMALL,
                    )
                )
        return out


_SPOTBUGS_RANK = lambda rank: Severity.HIGH if rank <= 4 else (Severity.MEDIUM if rank <= 9 else Severity.LOW)
_SPOTBUGS_CATEGORY = {
    "SECURITY": FindingCategory.SECURITY,
    "MALICIOUS_CODE": FindingCategory.SECURITY,
    "CORRECTNESS": FindingCategory.CORRECTNESS,
    "MT_CORRECTNESS": FindingCategory.CORRECTNESS,
    "PERFORMANCE": FindingCategory.MAINTAINABILITY,
    "STYLE": FindingCategory.STYLE,
    "BAD_PRACTICE": FindingCategory.STYLE,
    "I18N": FindingCategory.STYLE,
    "EXPERIMENTAL": FindingCategory.STYLE,
}


class SpotBugsAdapter(_JavaReportAdapter):
    tool_name = "spotbugs"
    _tool_key = "spotbugs"

    def _goal(self, build_tool):
        if build_tool == "maven":
            return ["mvn", "-B", "-ntp", "spotbugs:spotbugs"]
        return ["./gradlew", "spotbugsMain", "--no-daemon", "--console=plain", "--continue"]

    def _report_paths(self, build_tool):
        if build_tool == "maven":
            return ("target/spotbugsXml.xml",)
        return ("build/reports/spotbugs/main.xml", "build/reports/spotbugs/spotbugs.xml")

    def _parse(self, xml_text):
        root = ET.fromstring(xml_text)
        srcdirs = [d.text for d in root.findall("Project/SrcDir") if d.text]
        out: list[FindingData] = []
        for bug in root.findall("BugInstance"):
            try:
                rank = int(bug.get("rank", "20"))
            except ValueError:
                rank = 20
            category = _SPOTBUGS_CATEGORY.get(bug.get("category", ""), FindingCategory.CORRECTNESS)
            short = (bug.findtext("ShortMessage") or "").strip()
            long_msg = (bug.findtext("LongMessage") or short).strip()
            sl = bug.find("SourceLine")
            fpath = None
            line = None
            if sl is not None:
                rel = sl.get("sourcepath") or sl.get("sourcename")
                if rel and srcdirs:
                    fpath = f"{srcdirs[0].rstrip('/')}/{rel}"
                else:
                    fpath = rel
                line = int(sl.get("start")) if sl.get("start") else None
            out.append(
                FindingData(
                    severity=_SPOTBUGS_RANK(rank),
                    category=category,
                    title=f"{bug.get('type', 'BUG')}: {short}"[:480],
                    description=long_msg,
                    source_tool=self.tool_name,
                    rule_id=bug.get("type") or None,
                    file_path=fpath,
                    line_number=line,
                    effort=Effort.MEDIUM,
                )
            )
        return out


class JavaAnalyzerGroup:
    """One workspace per component: compile once, then the configured
    plugin analyzers (Checkstyle / PMD / SpotBugs)."""

    languages = ("Java",)

    def __init__(self, workspace_factory=_default_java_workspace):
        self._workspace_factory = workspace_factory
        self._compile = JavaCompileAdapter()
        self._plugins = [CheckstyleAdapter(), PmdAdapter(), SpotBugsAdapter()]

    def analyze(self, component_path: Path, *, language: str = "Java") -> LanguageAnalysisResult:
        files, lines = count_source(component_path, JAVA_EXTENSIONS)
        if files == 0:
            return LanguageAnalysisResult("Java", 0, 0, [], StaticAnalysisOutcome.NOT_APPLICABLE)

        build_tool = _detect_build_tool(component_path)
        tool_runs: list[ToolRunResult] = []

        try:
            with self._workspace_factory(component_path) as ws:
                if build_tool is None:
                    tool_runs.append(
                        ToolRunResult(
                            raw=RawToolOutput(
                                tool_name="java-compile",
                                status=AnalyzerStatus.UNAVAILABLE.value,
                                raw_output={"compileSucceeded": False},
                                duration_ms=0,
                                error="no Maven (pom.xml) or Gradle (build.gradle) build file — AIRS drives Java analysis through the project's own build tool",
                            ),
                            findings=[],
                        )
                    )
                else:
                    compile_raw = self._compile.run(ws, component_path, build_tool)
                    tool_runs.append(ToolRunResult(raw=compile_raw, findings=_safe_normalize(self._compile, compile_raw)))
                    compiled_ok = bool((compile_raw.raw_output or {}).get("compileSucceeded"))

                    for adapter in self._plugins:
                        try:
                            raw, findings = adapter.run(ws, component_path, build_tool, compiled_ok=compiled_ok)
                        except Exception as exc:  # noqa: BLE001 — one broken analyzer must not kill the others
                            raw = RawToolOutput(
                                tool_name=adapter.tool_name,
                                status=AnalyzerStatus.EXECUTION_ERROR.value,
                                raw_output={},
                                duration_ms=0,
                                error=f"{adapter.tool_name} adapter failed: {exc}",
                            )
                            findings = []
                        tool_runs.append(ToolRunResult(raw=raw, findings=findings))
        except Exception as exc:  # noqa: BLE001 — a sandbox failure is INSUFFICIENT_EVIDENCE, never a pass
            tool_runs.append(
                ToolRunResult(
                    raw=RawToolOutput(
                        tool_name="java-sandbox",
                        status=AnalyzerStatus.EXECUTION_ERROR.value,
                        raw_output={},
                        duration_ms=0,
                        error=f"analysis sandbox failed to start or run: {exc}",
                    ),
                    findings=[],
                )
            )

        for run in tool_runs:
            for f in run.findings:
                if f.file_path:
                    f.file_path = _relativize(f.file_path, component_path)

        outcome = compute_outcome(supported=True, files_analyzed=files, tool_runs=tool_runs)
        return LanguageAnalysisResult("Java", files, lines, tool_runs, outcome)


def _safe_normalize(adapter, raw: RawToolOutput) -> list[FindingData]:
    try:
        return adapter.normalize(raw)
    except Exception:  # noqa: BLE001
        return []
