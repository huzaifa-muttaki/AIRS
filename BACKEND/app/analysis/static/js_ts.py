"""
JavaScript / TypeScript static analysis — runs inside a disposable,
isolated `CommandWorkspace` container (same isolation as the deployment
`build.build` check: non-root, no AIRS secrets, network for installs
only). Never touches the host and never writes back to the uploaded
project on disk.

Analyzers:
  * ESLint  — code quality / correctness. Prefers the project's own
    ESLint + config; falls back to a conservative "AIRS Default" ruleset
    (core rules only, no plugins) written into the *throwaway container*,
    never into the uploaded project. Pure-JS scope only for the default
    ruleset (espree can't parse TypeScript without a TS parser the
    project would have to provide).
  * tsc    — TypeScript type checking (`tsc --noEmit`). Only when a
    tsconfig.json exists AND `typescript` resolves. The same run is
    reused by the deployment `build.typecheck` check (no double compile).

Every not-run reason is an explicit AnalyzerStatus — UNAVAILABLE /
EXECUTION_ERROR / NOT_APPLICABLE — never silently a pass.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from pathlib import Path

from app.analysis.static.base import AnalyzerStatus, FindingData, RawToolOutput
from app.analysis.static.outcomes import (
    LanguageAnalysisResult,
    StaticAnalysisOutcome,
    ToolRunResult,
    compute_outcome,
)
from app.analysis.static.source_count import (
    JS_TS_EXTENSIONS,
    TS_EXTENSIONS,
    count_source,
)
from app.core.config import get_settings
from app.models.enums import Effort, FindingCategory, Severity

settings = get_settings()

# Last ESLint 8 release — eslintrc format, no mandatory flat config, the
# broadest-compatibility choice for the AIRS Default fallback.
_AIRS_ESLINT_VERSION = "8.57.1"

# Conservative, high-signal core rules only. No stylistic nitpicking, no
# plugins (so nothing needs plugin resolution inside the container).
_AIRS_DEFAULT_ESLINTRC = {
    "root": True,
    "env": {"browser": True, "node": True, "es2022": True},
    "parserOptions": {"ecmaVersion": "latest", "sourceType": "module", "ecmaFeatures": {"jsx": True}},
    "rules": {
        "no-undef": "error",
        "no-unreachable": "error",
        "no-dupe-keys": "error",
        "no-dupe-args": "error",
        "no-func-assign": "error",
        "no-import-assign": "error",
        "no-obj-calls": "error",
        "no-sparse-arrays": "warn",
        "no-unsafe-negation": "error",
        "use-isnan": "error",
        "valid-typeof": "error",
        "no-cond-assign": ["error", "always"],
        "no-constant-condition": "warn",
        "no-debugger": "error",
        "no-empty": "warn",
        "no-unused-vars": ["warn", {"args": "none", "ignoreRestSiblings": True}],
        "eqeqeq": ["warn", "smart"],
        "no-fallthrough": "warn",
        "no-redeclare": "error",
    },
}

_ESLINT_SEVERITY = {2: Severity.HIGH, 1: Severity.LOW}
# Rules whose violation is a provable bug, not a style preference.
_ESLINT_CORRECTNESS_RULES = {
    "no-undef",
    "no-unreachable",
    "no-dupe-keys",
    "no-dupe-args",
    "no-func-assign",
    "no-import-assign",
    "no-obj-calls",
    "no-unsafe-negation",
    "use-isnan",
    "valid-typeof",
    "no-cond-assign",
    "no-redeclare",
    "no-const-assign",
    "no-this-before-super",
    "getter-return",
    "no-setter-return",
}
_ESLINT_SECURITY_RULE_PREFIXES = ("security/", "no-eval", "no-implied-eval", "no-new-func")


def _eslint_category(rule_id: str | None) -> FindingCategory:
    if not rule_id:
        return FindingCategory.MAINTAINABILITY
    if any(rule_id.startswith(p) or rule_id == p for p in _ESLINT_SECURITY_RULE_PREFIXES):
        return FindingCategory.SECURITY
    if rule_id in _ESLINT_CORRECTNESS_RULES:
        return FindingCategory.CORRECTNESS
    return FindingCategory.STYLE


def _detect_package_manager(component_path: Path) -> list[str]:
    if (component_path / "pnpm-lock.yaml").is_file():
        return ["pnpm", "install", "--prefer-offline"]
    if (component_path / "yarn.lock").is_file():
        return ["yarn", "install", "--non-interactive"]
    return ["npm", "install", "--no-audit", "--no-fund"]


def _project_manifest(component_path: Path) -> dict:
    manifest = component_path / "package.json"
    if not manifest.is_file():
        return {}
    try:
        data = json.loads(manifest.read_text(encoding="utf-8", errors="ignore"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _project_has_dep(manifest: dict, name: str) -> bool:
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        section = manifest.get(key)
        if isinstance(section, dict) and name in section:
            return True
    return False


_ESLINT_CONFIG_FILES = (
    ".eslintrc",
    ".eslintrc.js",
    ".eslintrc.cjs",
    ".eslintrc.json",
    ".eslintrc.yml",
    ".eslintrc.yaml",
    "eslint.config.js",
    "eslint.config.mjs",
    "eslint.config.cjs",
    "eslint.config.ts",
)


def _project_eslint_config(component_path: Path, manifest: dict) -> bool:
    if any((component_path / name).is_file() for name in _ESLINT_CONFIG_FILES):
        return True
    return "eslintConfig" in manifest


@contextmanager
def _default_workspace(component_path: Path):
    """Real sandbox workspace. Separated out so tests inject a fake."""
    from app.analysis.sandbox.command_runner import CommandWorkspace, image_for_language

    image = image_for_language("JavaScript")
    with CommandWorkspace(image, component_path) as ws:
        yield ws


class ESLintAdapter:
    language = "JavaScript"
    tool_name = "eslint"

    def run(self, workspace, component_path: Path, *, deps_installed: bool) -> RawToolOutput:
        manifest = _project_manifest(component_path)
        project_has_eslint = _project_has_dep(manifest, "eslint")
        has_project_config = _project_eslint_config(component_path, manifest)

        use_project = project_has_eslint and has_project_config and deps_installed
        if use_project:
            eslint_cmd = ["npx", "--no-install", "eslint"]
            config_args: list[str] = []
            config_label = "project config"
            targets = ["."]
        else:
            eslint_cmd = ["npx", "--yes", f"eslint@{_AIRS_ESLINT_VERSION}"]
            # Write the AIRS Default config into the *container* (not the
            # project dir) and point ESLint at it explicitly.
            cfg_path = "/tmp/airs-eslintrc.json"
            write = workspace.run(
                ["sh", "-c", f"cat > {cfg_path} <<'AIRS_EOF'\n{json.dumps(_AIRS_DEFAULT_ESLINTRC)}\nAIRS_EOF"]
            )
            if write.exit_code not in (0, None):
                return RawToolOutput(
                    tool_name=self.tool_name,
                    status=AnalyzerStatus.EXECUTION_ERROR.value,
                    raw_output={"stderr": write.stderr[:4000]},
                    duration_ms=write.duration_ms,
                    error="could not stage the AIRS Default ESLint config in the sandbox",
                    config_label="AIRS Default",
                )
            config_args = ["--no-eslintrc", "--config", cfg_path]
            config_label = "AIRS Default"
            # espree (no TS parser) — pure JS/JSX only for the default ruleset.
            targets = ["--ext", ".js,.jsx,.mjs,.cjs", "."]

        cmd = [*eslint_cmd, "-f", "json", *config_args, *targets]
        result = workspace.run(cmd, timeout_seconds=settings.analysis_subprocess_timeout_seconds * 3)

        if result.timed_out:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.EXECUTION_ERROR.value,
                raw_output={},
                duration_ms=result.duration_ms,
                error="ESLint timed out",
                config_label=config_label,
            )

        combined = f"{result.stdout}\n{result.stderr}".lower()
        if result.exit_code is None or "command not found" in combined or "npm error" in combined and not result.stdout.strip():
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.UNAVAILABLE.value,
                raw_output={"stderr": (result.stderr or "")[:4000]},
                duration_ms=result.duration_ms,
                error="ESLint could not be resolved or downloaded in the sandbox",
                config_label=config_label,
            )

        try:
            payload = json.loads(result.stdout) if result.stdout.strip() else []
        except json.JSONDecodeError:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.EXECUTION_ERROR.value,
                raw_output={"stdout": result.stdout[:2000], "stderr": result.stderr[:4000]},
                duration_ms=result.duration_ms,
                error="could not parse ESLint JSON output",
                config_label=config_label,
            )

        return RawToolOutput(
            tool_name=self.tool_name,
            status=AnalyzerStatus.OK.value,
            raw_output={"results": payload},
            duration_ms=result.duration_ms,
            config_label=config_label,
        )

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if not raw.ran:
            return []
        findings: list[FindingData] = []
        for file_result in raw.raw_output.get("results", []):
            rel = file_result.get("filePath", "")
            for msg in file_result.get("messages", []):
                rule_id = msg.get("ruleId")
                sev = _ESLINT_SEVERITY.get(msg.get("severity"), Severity.LOW)
                # A fatal parse error has no ruleId and severity 2.
                if msg.get("fatal"):
                    category = FindingCategory.CORRECTNESS
                    title = f"ESLint could not parse this file: {msg.get('message', '')}".strip()
                else:
                    category = _eslint_category(rule_id)
                    title = msg.get("message", "ESLint finding")
                findings.append(
                    FindingData(
                        severity=sev,
                        category=category,
                        title=title,
                        description=f"{rule_id}: {msg.get('message', '')}" if rule_id else msg.get("message", ""),
                        source_tool=self.tool_name,
                        rule_id=rule_id,
                        file_path=rel or None,
                        line_number=msg.get("line"),
                        column_number=msg.get("column"),
                        reference_url=(f"https://eslint.org/docs/latest/rules/{rule_id}" if rule_id and "/" not in rule_id else None),
                        effort=Effort.SMALL,
                    )
                )
        return findings


_TSC_LINE = re.compile(
    r"^(?P<file>[^\s(][^(]*)\((?P<line>\d+),(?P<col>\d+)\):\s+error\s+(?P<code>TS\d+):\s+(?P<msg>.*)$"
)


class TscAdapter:
    language = "TypeScript"
    tool_name = "tsc"

    def applicable(self, component_path: Path) -> bool:
        return (component_path / "tsconfig.json").is_file()

    def run(self, workspace, component_path: Path, *, deps_installed: bool) -> RawToolOutput:
        if not self.applicable(component_path):
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.NOT_APPLICABLE.value,
                raw_output={},
                duration_ms=0,
                error="no tsconfig.json — nothing to type-check",
            )
        if not deps_installed:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.UNAVAILABLE.value,
                raw_output={},
                duration_ms=0,
                error="dependency installation did not succeed, so the project's TypeScript could not be resolved",
            )

        version = workspace.run(["npx", "--no-install", "tsc", "--version"])
        if version.exit_code != 0 or "Version" not in (version.stdout or ""):
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.UNAVAILABLE.value,
                raw_output={"stderr": (version.stderr or "")[:2000]},
                duration_ms=version.duration_ms,
                error="the project does not have a resolvable 'typescript' dependency",
            )

        result = workspace.run(
            ["npx", "--no-install", "tsc", "--noEmit", "--pretty", "false"],
            timeout_seconds=settings.deployment_validation_build_timeout_seconds,
        )
        if result.timed_out:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.EXECUTION_ERROR.value,
                raw_output={},
                duration_ms=result.duration_ms,
                error="tsc timed out",
            )
        # tsc exit 0 = clean; exit 1/2 with diagnostics on stdout = ran
        # fine, found type errors; anything else with no parseable
        # diagnostics = a real execution failure.
        out = f"{result.stdout}\n{result.stderr}"
        parsed = [m.groupdict() for m in (_TSC_LINE.match(ln) for ln in out.splitlines()) if m]
        if result.exit_code == 0:
            return RawToolOutput(
                tool_name=self.tool_name, status=AnalyzerStatus.OK.value, raw_output={"errors": []}, duration_ms=result.duration_ms
            )
        if parsed:
            return RawToolOutput(
                tool_name=self.tool_name,
                status=AnalyzerStatus.OK.value,
                raw_output={"errors": parsed},
                duration_ms=result.duration_ms,
            )
        return RawToolOutput(
            tool_name=self.tool_name,
            status=AnalyzerStatus.EXECUTION_ERROR.value,
            raw_output={"stdout": result.stdout[:2000], "stderr": result.stderr[:4000], "exitCode": result.exit_code},
            duration_ms=result.duration_ms,
            error=f"tsc exited {result.exit_code} with no parseable diagnostics",
        )

    def normalize(self, raw: RawToolOutput) -> list[FindingData]:
        if not raw.ran:
            return []
        findings: list[FindingData] = []
        for err in raw.raw_output.get("errors", []):
            code = err.get("code", "")
            findings.append(
                FindingData(
                    severity=Severity.HIGH,
                    category=FindingCategory.CORRECTNESS,
                    title=f"Type error {code}: {err.get('msg', '').strip()}"[:480],
                    description=err.get("msg", "").strip(),
                    source_tool=self.tool_name,
                    rule_id=code or None,
                    file_path=err.get("file", "").strip() or None,
                    line_number=int(err["line"]) if err.get("line") else None,
                    column_number=int(err["col"]) if err.get("col") else None,
                    reference_url=(f"https://typescript.tv/errors/#{code}" if code else None),
                    effort=Effort.MEDIUM,
                )
            )
        return findings


class JsTsAnalyzerGroup:
    """One workspace per component: npm install once, then ESLint + tsc."""

    languages = ("JavaScript", "TypeScript")

    def __init__(self, workspace_factory=_default_workspace):
        self._workspace_factory = workspace_factory
        self._eslint = ESLintAdapter()
        self._tsc = TscAdapter()

    def analyze(self, component_path: Path, *, language: str = "JavaScript") -> LanguageAnalysisResult:
        files, lines = count_source(component_path, JS_TS_EXTENSIONS)
        has_ts = count_source(component_path, TS_EXTENSIONS)[0] > 0
        reported_language = "TypeScript" if has_ts else "JavaScript"

        if files == 0:
            return LanguageAnalysisResult(
                language=reported_language,
                files_analyzed=0,
                lines_analyzed=0,
                tool_runs=[],
                outcome=StaticAnalysisOutcome.NOT_APPLICABLE,
            )

        tool_runs: list[ToolRunResult] = []
        try:
            with self._workspace_factory(component_path) as ws:
                install = ws.run(_detect_package_manager(component_path), timeout_seconds=settings.deployment_validation_build_timeout_seconds)
                deps_installed = install.exit_code == 0 and not install.timed_out

                eslint_raw = self._eslint.run(ws, component_path, deps_installed=deps_installed)
                tool_runs.append(ToolRunResult(raw=eslint_raw, findings=self._safe_normalize(self._eslint, eslint_raw)))

                tsc_raw = self._tsc.run(ws, component_path, deps_installed=deps_installed)
                tool_runs.append(ToolRunResult(raw=tsc_raw, findings=self._safe_normalize(self._tsc, tsc_raw)))
        except Exception as exc:  # noqa: BLE001 — a sandbox failure is INSUFFICIENT_EVIDENCE, never a pass
            tool_runs.append(
                ToolRunResult(
                    raw=RawToolOutput(
                        tool_name="js-ts-sandbox",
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
        return LanguageAnalysisResult(
            language=reported_language,
            files_analyzed=files,
            lines_analyzed=lines,
            tool_runs=tool_runs,
            outcome=outcome,
        )

    @staticmethod
    def _safe_normalize(adapter, raw: RawToolOutput) -> list[FindingData]:
        try:
            return adapter.normalize(raw)
        except Exception:  # noqa: BLE001
            return []


def _relativize(file_path: str, root: Path) -> str:
    """ESLint/tsc run inside the container at /workspace. Their paths are
    either POSIX-absolute under /workspace or already relative — strip to
    a clean project-relative POSIX path either way."""
    from pathlib import PurePosixPath

    norm = file_path.replace("\\", "/").strip()
    posix = PurePosixPath(norm)
    if posix.is_absolute():
        parts = posix.parts
        if "workspace" in parts:
            idx = parts.index("workspace")
            return str(PurePosixPath(*parts[idx + 1 :]))
        return norm.lstrip("/")
    return str(PurePosixPath(*[p for p in posix.parts if p not in (".", "")]))
