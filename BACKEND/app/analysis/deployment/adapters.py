"""
Language adapters — the extension point for future ecosystem support
(Go, C#, C/C++, Rust, etc.), per the Deployment Validation Engine's
architecture. Each adapter answers a small, fixed set of questions for
its language: how to install dependencies, how to build, how to type-
check (if applicable), how to run tests. Adding a new language means
adding one new adapter class and one registry entry here — nothing in
plan.py's applicability rules, evaluator.py's verdict logic,
engine.py's orchestration, persistence, the API, or Celery integration
needs to change.

Adapters operate on one ProjectComponent at a time, not the whole
ProjectProfile — a full-stack upload's frontend and backend each get
their own adapter call, scoped to their own root_path. A single-
component project still has exactly one ProjectComponent, so nothing
about today's Python/Node behavior changes.

Kept deliberately small: Python, Node, Java, and static HTML/CSS/JS are
implemented (see Settings.deployment_validation_*_image, app/core/config.py,
for their sandbox images). Everything else falls through get_adapter()
returning None — every check executor already treats that as
NOT_ASSESSED ("AIRS doesn't yet support X"), never as a failure and
never as an implicit pass. See app/analysis/deployment/checks/*.py and
app/analysis/deployment/plan.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from app.models.project_component import ProjectComponent


class LanguageAdapter(Protocol):
    """Structural interface — a new adapter (e.g. a future GoAdapter)
    only needs to implement these methods; it doesn't need to inherit
    from anything. Each returns None when a command genuinely can't be
    determined (missing manifest, no recognized script, no applicable
    concept for this language, etc.) — callers must treat None as
    NOT_ASSESSED (or NOT_APPLICABLE, per the specific check's own
    applicability rule), never invent a fallback command."""

    def install_command(self, component: ProjectComponent) -> list[str] | None: ...

    def build_commands(self, component: ProjectComponent, component_path: Path) -> list[list[str]] | None: ...

    def typecheck_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None: ...

    def test_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None: ...


class PythonAdapter:
    def install_command(self, component: ProjectComponent) -> list[str] | None:
        manifest = component.dependency_manifest
        if manifest and manifest.endswith("requirements.txt"):
            return ["pip", "install", "--no-input", "-r", "requirements.txt"]
        if manifest and manifest.endswith("pyproject.toml"):
            return ["pip", "install", "--no-input", "."]
        return None  # Pipfile etc. — no safe, non-guessed command in this phase

    def build_commands(self, component: ProjectComponent, component_path: Path) -> list[list[str]] | None:
        # Only ever invoked once plan.py has decided a Python build
        # check is applicable at all (library package + a real build
        # backend) — see plan.py's _build_applicability().
        return [["pip", "install", "--no-input", "build"], ["python", "-m", "build", "--outdir", "/tmp/build-out"]]

    def typecheck_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return None  # Python static analysis is the existing, separate Phase 5 system — not duplicated here.

    def test_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        # "python -m X", not a bare "X" — console scripts from a
        # non-root `pip install` land in $HOME/.local/bin, which isn't
        # on PATH inside the sandbox; `python -m` resolves the
        # installed package directly through Python's own import
        # system regardless of PATH.
        if component.test_framework == "pytest":
            return ["python", "-m", "pytest"]
        if component.test_framework == "unittest":
            return ["python", "-m", "unittest", "discover"]
        return None


class NodeAdapter:
    def install_command(self, component: ProjectComponent) -> list[str] | None:
        if not component.dependency_manifest or not component.dependency_manifest.endswith("package.json"):
            return None
        if component.package_manager == "yarn":
            return ["yarn", "install", "--non-interactive"]
        if component.package_manager == "pnpm":
            return ["pnpm", "install"]
        return ["npm", "install"]

    def build_commands(self, component: ProjectComponent, component_path: Path) -> list[list[str]] | None:
        command = self._package_json_script(component, component_path, "build")
        if command is None:
            return None
        return [command]

    def typecheck_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        if component.primary_language != "TypeScript":
            return None
        if not (component_path / "tsconfig.json").is_file():
            return None
        # npx resolves the project's own installed typescript version
        # (via node_modules/.bin) rather than assuming a global tsc —
        # respects whatever the project actually pinned.
        return ["npx", "--no-install", "tsc", "--noEmit"]

    def test_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return self._package_json_script(component, component_path, "test")

    def _package_json_script(self, component: ProjectComponent, component_path: Path, script_name: str) -> list[str] | None:
        package_json = component_path / "package.json"
        if not package_json.is_file():
            return None
        try:
            data = json.loads(package_json.read_text(encoding="utf-8", errors="ignore"))
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(data.get("scripts"), dict) or script_name not in data["scripts"]:
            return None
        if component.package_manager == "yarn":
            return ["yarn", script_name]
        if component.package_manager == "pnpm":
            return ["pnpm", script_name]
        if script_name == "test":
            return ["npm", "test"]
        return ["npm", "run", script_name]


class JavaAdapter:
    """Prefers the project's own Maven/Gradle wrapper (mvnw/gradlew)
    when present — the same principle real CI systems use: respect
    whatever build-tool version the project's authors actually pinned,
    rather than assuming a specific system-installed Maven/Gradle.
    Falls back to the sandbox image's system `mvn` when no wrapper is
    committed — but NOT to a system `gradle`: the shared Java sandbox
    image (Settings.deployment_validation_java_image) is Maven-based and
    has no Gradle installed at all, confirmed directly (`which gradle`
    exits non-zero in that image). Returning a "gradle ..." command
    AIRS knows will fail with "command not found" would produce a
    fabricated FAIL (a real exit code, but not real evidence about the
    project) instead of the honest NOT_ASSESSED this situation actually
    calls for — the executor already treats a None command that way."""

    def _tool(self, component_path: Path, wrapper_name: str, system_name: str) -> str:
        wrapper = component_path / wrapper_name
        return f"./{wrapper_name}" if wrapper.is_file() else system_name

    def install_command(self, component: ProjectComponent) -> list[str] | None:
        if component.build_system == "maven":
            return None  # Maven has no separate "resolve-only" step worth running before build/test
        if component.build_system == "gradle":
            return None  # same — Gradle resolves dependencies as part of any real task
        return None

    def build_commands(self, component: ProjectComponent, component_path: Path) -> list[list[str]] | None:
        if component.build_system == "maven":
            tool = self._tool(component_path, "mvnw", "mvn")
            return [[tool, "package", "-DskipTests", "-B"]]
        if component.build_system == "gradle":
            tool = self._gradle_tool(component_path)
            if tool is None:
                return None
            return [[tool, "build", "-x", "test", "--no-daemon"]]
        return None

    def typecheck_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return None  # compilation IS the type-check for Java — covered by build_commands, not a separate step

    def test_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        if component.build_system == "maven":
            tool = self._tool(component_path, "mvnw", "mvn")
            return [tool, "test", "-B"]
        if component.build_system == "gradle":
            tool = self._gradle_tool(component_path)
            if tool is None:
                return None
            return [tool, "test", "--no-daemon"]
        return None

    def _gradle_tool(self, component_path: Path) -> str | None:
        wrapper = component_path / "gradlew"
        if wrapper.is_file():
            return "./gradlew"
        return None  # no system gradle in the shared Java sandbox image — see class docstring


class StaticWebAdapter:
    """A plain static site (index.html/style.css/script.js, no
    package.json) has nothing to install, build, or test in the
    traditional sense — every method here honestly returns None, which
    the executors already treat as NOT_ASSESSED/NOT_APPLICABLE rather
    than a failure. See checks/static_assets.py for the real check this
    project type actually gets (local asset reference validation,
    pure static analysis, no execution needed at all)."""

    def install_command(self, component: ProjectComponent) -> list[str] | None:
        return None

    def build_commands(self, component: ProjectComponent, component_path: Path) -> list[list[str]] | None:
        return None

    def typecheck_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return None

    def test_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return None


# The single source of truth for "which languages can AIRS currently
# execute deployment-validation commands for". Must be kept in sync
# with app/analysis/sandbox/command_runner.py's image_for_language() —
# both are keyed by the same strings; adding a language means updating
# both deliberately (see that function's own docstring).
_node_adapter = NodeAdapter()
_ADAPTERS: dict[str, LanguageAdapter] = {
    "Python": PythonAdapter(),
    "JavaScript": _node_adapter,
    "TypeScript": _node_adapter,
    "Java": JavaAdapter(),
    "HTML": StaticWebAdapter(),
}


def get_adapter(primary_language: str | None) -> LanguageAdapter | None:
    """None means AIRS doesn't yet have a language adapter for this
    component. Every caller must treat that as NOT_ASSESSED — real
    evidence a check matters, paired with "AIRS can't assess it" —
    never as a failure and never as an implicit pass."""
    if primary_language is None:
        return None
    return _ADAPTERS.get(primary_language)


def supported_languages() -> list[str]:
    return sorted(_ADAPTERS)
