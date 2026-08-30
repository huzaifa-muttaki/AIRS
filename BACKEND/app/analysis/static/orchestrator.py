"""
StaticAnalysisOrchestrator — BACKEND_ARCHITECTURE.md §8. Language-
dispatched: it inspects the project (via the ProjectProfile when
available, else a file-extension census) and runs the matching analyzer
group per language.

  Python              -> host subprocesses (pylint / bandit / radon)  [unchanged]
  JavaScript / TS     -> sandboxed ESLint + tsc  (app/analysis/static/js_ts.py)
  anything else        -> UNSUPPORTED, honestly recorded — never a pass

Each group's failure (missing binary, crash, sandbox error) is contained:
one broken tool doesn't take the others down and doesn't fail the
pipeline stage — see app/worker/tasks.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.analysis.static.bandit_adapter import BanditAdapter
from app.analysis.static.base import AnalyzerStatus, FindingData, RawToolOutput
from app.analysis.static.outcomes import (
    LanguageAnalysisResult,
    StaticAnalysisOutcome,
    ToolRunResult,
    compute_outcome,
)
from app.analysis.static.pylint_adapter import PylintAdapter
from app.analysis.static.radon_adapter import RadonAdapter
from app.analysis.static.source_count import (
    JAVA_EXTENSIONS,
    JS_TS_EXTENSIONS,
    PYTHON_EXTENSIONS,
    count_source,
    iter_source_files,
)

# Kept as a module-level name for back-compat with existing tests that
# monkeypatch `orchestrator_module.PylintAdapter`.
ADAPTERS = [PylintAdapter(), BanditAdapter(), RadonAdapter()]

_LANGUAGE_EXTENSIONS = {
    "Python": PYTHON_EXTENSIONS,
    "JavaScript": JS_TS_EXTENSIONS,
    "TypeScript": JS_TS_EXTENSIONS,
    "Java": JAVA_EXTENSIONS,
}


@dataclass
class StaticAnalysisRunResult:
    languages: list[LanguageAnalysisResult] = field(default_factory=list)

    @property
    def files_scanned(self) -> int:
        return sum(lang.files_analyzed for lang in self.languages)

    @property
    def lines_scanned(self) -> int:
        return sum(lang.lines_analyzed for lang in self.languages)

    @property
    def findings(self) -> list[FindingData]:
        return [f for lang in self.languages for f in lang.findings]

    @property
    def tool_runs(self) -> list[ToolRunResult]:
        return [run for lang in self.languages for run in lang.tool_runs]

    @property
    def tool_results(self) -> list[RawToolOutput]:
        return [run.raw for run in self.tool_runs]


class PythonAnalyzerGroup:
    language = "Python"

    def analyze(self, component_path: Path, *, language: str = "Python") -> LanguageAnalysisResult:
        files, lines = count_source(component_path, PYTHON_EXTENSIONS)
        if files == 0:
            return LanguageAnalysisResult("Python", 0, 0, [], StaticAnalysisOutcome.NOT_APPLICABLE)

        tool_runs: list[ToolRunResult] = []
        for adapter in ADAPTERS:
            try:
                raw = adapter.run(component_path)
            except Exception as exc:  # noqa: BLE001 — one bad tool must not kill the others
                raw = RawToolOutput(
                    tool_name=adapter.tool_name,
                    status=AnalyzerStatus.EXECUTION_ERROR.value,
                    raw_output={},
                    duration_ms=0,
                    error=str(exc),
                )
            try:
                findings = adapter.normalize(raw)
            except Exception:  # noqa: BLE001
                findings = []
            for f in findings:
                if f.file_path:
                    f.file_path = _relativize(f.file_path, component_path)
            tool_runs.append(ToolRunResult(raw=raw, findings=findings))

        outcome = compute_outcome(supported=True, files_analyzed=files, tool_runs=tool_runs)
        return LanguageAnalysisResult("Python", files, lines, tool_runs, outcome)


class _JsTsGroupProxy:
    """Lazily constructs the real JsTsAnalyzerGroup so importing the
    orchestrator never imports docker-dependent code (keeps the Python
    path and its tests hermetic)."""

    language = "JavaScript"

    def __init__(self, factory=None):
        self._factory = factory
        self._impl = None

    def analyze(self, component_path: Path, *, language: str = "JavaScript") -> LanguageAnalysisResult:
        if self._impl is None:
            from app.analysis.static.js_ts import JsTsAnalyzerGroup

            self._impl = JsTsAnalyzerGroup(**({"workspace_factory": self._factory} if self._factory else {}))
        return self._impl.analyze(component_path, language=language)


class _JavaGroupProxy:
    """Lazily constructs JavaAnalyzerGroup so importing the orchestrator
    never imports docker-dependent code."""

    language = "Java"

    def __init__(self, factory=None):
        self._factory = factory
        self._impl = None

    def analyze(self, component_path: Path, *, language: str = "Java") -> LanguageAnalysisResult:
        if self._impl is None:
            from app.analysis.static.java import JavaAnalyzerGroup

            self._impl = JavaAnalyzerGroup(**({"workspace_factory": self._factory} if self._factory else {}))
        return self._impl.analyze(component_path, language=language)


def default_groups() -> dict[str, object]:
    js = _JsTsGroupProxy()
    return {
        "Python": PythonAnalyzerGroup(),
        "JavaScript": js,
        "TypeScript": js,
        "Java": _JavaGroupProxy(),
    }


class StaticAnalysisOrchestrator:
    def __init__(self, groups: dict | None = None):
        self._groups = groups if groups is not None else default_groups()

    def run(self, project_path: Path, profile=None) -> StaticAnalysisRunResult:
        targets = self._targets(project_path, profile)
        languages: list[LanguageAnalysisResult] = []
        for language, path in targets:
            group = self._groups.get(language)
            if group is None:
                files, lines = count_source(path, _extensions_for_unknown(path))
                languages.append(
                    LanguageAnalysisResult(language, files, lines, [], StaticAnalysisOutcome.UNSUPPORTED)
                )
                continue
            languages.append(group.analyze(path, language=language))
        return StaticAnalysisRunResult(languages=languages)

    def _targets(self, project_path: Path, profile) -> list[tuple[str, Path]]:
        """(language, path) pairs to analyze. Prefers the detected
        components; falls back to an extension census of the whole tree."""
        if profile is not None and getattr(profile, "components", None):
            seen: dict[str, Path] = {}
            for comp in profile.components:
                lang = comp.primary_language
                if not lang:
                    continue
                root = (comp.root_path or "").strip("/")
                path = project_path / root if root else project_path
                seen.setdefault(lang, path if path.is_dir() else project_path)
            if seen:
                return list(seen.items())

        census: list[tuple[str, Path]] = []
        for language, exts in {
            "Python": PYTHON_EXTENSIONS,
            "JavaScript": JS_TS_EXTENSIONS,
            "Java": JAVA_EXTENSIONS,
        }.items():
            if count_source(project_path, exts)[0] > 0:
                census.append((language, project_path))
        # An UNKNOWN-language project with source files but nothing we
        # recognize -> record it as UNSUPPORTED so the report says so.
        if not census and _has_any_code(project_path):
            census.append((_guess_language(project_path), project_path))
        return census


_UNKNOWN_CODE_EXTS = {
    ".go": "Go",
    ".rb": "Ruby",
    ".rs": "Rust",
    ".php": "PHP",
    ".cs": "C#",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".scala": "Scala",
    ".c": "C",
    ".cpp": "C++",
}


def _has_any_code(project_path: Path) -> bool:
    return len(iter_source_files(project_path, set(_UNKNOWN_CODE_EXTS))) > 0


def _guess_language(project_path: Path) -> str:
    counts: dict[str, int] = {}
    for ext, lang in _UNKNOWN_CODE_EXTS.items():
        counts[lang] = counts.get(lang, 0) + len(iter_source_files(project_path, {ext}))
    return max(counts, key=counts.get) if counts else "Unknown"


def _extensions_for_unknown(project_path: Path) -> set[str]:
    return set(_UNKNOWN_CODE_EXTS)


def _relativize(file_path: str, project_path: Path) -> str:
    try:
        return str(Path(file_path).resolve().relative_to(project_path.resolve()))
    except ValueError:
        return file_path
