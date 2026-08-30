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

from app.models.enums import ComponentRole
from app.models.project_component import ProjectComponent

# Browser-bundler build systems: the deployment artifact is a directory of
# static files, servable by any static host — there is no application
# server process to "start". `next` is deliberately excluded — a Next.js
# app has a real server (`next start`).
_SPA_BUILD_SYSTEMS = {"vite", "webpack", "parcel", "craco", "react-scripts"}
_SPA_FRAMEWORKS = {"React", "Vue", "Svelte"}


def is_browser_spa_component(component: ProjectComponent) -> bool:
    """A frontend single-page app built by a browser bundler (Vite, CRA,
    webpack, Parcel). Its build output is static files; it has no server
    process to start, so `node src/main.jsx` (a browser entry module) is
    never a valid start command for it. A component that carries its own
    explicit start command (a Procfile `web:` line or a package.json
    `start` script) is NOT treated as a static SPA — the author declared
    how to run it, and AIRS honours that."""
    if component.start_command:
        return False
    if component.build_system in _SPA_BUILD_SYSTEMS:
        return True
    # No recognised build system, but an unambiguously frontend framework
    # in a frontend role — still a browser SPA (e.g. CRA, which hides its
    # webpack config).
    return (
        component.build_system is None
        and component.framework in _SPA_FRAMEWORKS
        and component.role == ComponentRole.FRONTEND
    )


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

    def start_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        """How to start this component as a long-running service, for the
        non-Docker application-startup check (checks/startup_health.py).
        None when no safe, non-guessed start command exists — the check
        then reports NOT_ASSESSED, never a fabricated failure."""
        ...


def _procfile_web_command(component_path: Path) -> list[str] | None:
    """A `Procfile` `web:` line is an explicit, authoritative start
    declaration — respected here as a fallback for when the detector
    didn't persist a component.start_command."""
    procfile = component_path / "Procfile"
    if not procfile.is_file():
        return None
    try:
        text = procfile.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    import shlex

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("web:"):
            command = stripped[4:].strip()
            if command:
                try:
                    return shlex.split(command)
                except ValueError:
                    return None
    return None


def component_relative_entry_point(component: ProjectComponent) -> str | None:
    """`ProjectComponent.entry_point` is stored project-relative (e.g.
    "backend/app/main.py"); a CommandWorkspace is scoped to the
    component's own subdirectory, so strip the component root prefix
    before using it as a command argument."""
    entry = component.entry_point
    if not entry:
        return None
    root = (component.root_path or "").strip("/")
    if root and entry.startswith(root + "/"):
        return entry[len(root) + 1 :]
    return entry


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

    def start_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        procfile = _procfile_web_command(component_path)
        if procfile is not None:
            return procfile
        entry = component_relative_entry_point(component)
        if entry is None:
            return None
        # `python <entry>` — works when the entry point starts a server
        # itself (uvicorn.run(...), app.run(...), etc., typically under a
        # `if __name__ == "__main__":` guard). If it doesn't bind a port,
        # the startup check reports that honestly rather than failing the
        # project. No ASGI/WSGI target is guessed (main:app) — that would
        # be inventing structure AIRS didn't actually detect.
        return ["python", entry]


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

    def start_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        procfile = _procfile_web_command(component_path)
        if procfile is not None:
            return procfile
        # Prefer the project's own declared "start" script — that's the
        # authoritative "how do you run this" answer.
        script = self._package_json_script(component, component_path, "start")
        if script is not None:
            return script
        # A browser-bundler SPA has no server entry point — its entry file
        # (e.g. src/main.jsx) is a browser module Node cannot execute.
        # Return None; the startup check reports NOT_APPLICABLE for it
        # (see app/analysis/deployment/plan.py::_startup_check).
        if is_browser_spa_component(component):
            return None
        entry = component_relative_entry_point(component)
        if entry is not None:
            # M3-B: `node` (Node 20) cannot execute a .ts/.tsx entry
            # directly. Without a `start` script or a tsx/ts-node runner
            # there is no safe way to start a TypeScript service —
            # return None so the check reports NOT_ASSESSED rather than a
            # fabricated FAIL from `node index.ts`.
            if entry.endswith((".ts", ".tsx", ".mts", ".cts")) and not self._has_ts_runner(component_path):
                return None
            return ["node", entry]
        return None

    @staticmethod
    def _has_ts_runner(component_path: Path) -> bool:
        package_json = component_path / "package.json"
        if not package_json.is_file():
            return False
        try:
            data = json.loads(package_json.read_text(encoding="utf-8", errors="ignore"))
        except (json.JSONDecodeError, TypeError):
            return False
        deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
        return any(r in deps for r in ("tsx", "ts-node", "ts-node-dev", "@swc-node/register"))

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

    def start_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        # A Java service is started from its BUILT artifact, not from
        # source — and the jar name can't be predicted statically. The
        # non-Docker startup check (checks/startup_health.py) builds the
        # project in the sandbox, discovers the jar on the real
        # filesystem, and runs `java -jar <jar>`. See jar_listing_command
        # / pick_runnable_jar below.
        return None

    def jar_listing_command(self) -> list[str]:
        """Lists candidate JARs after a `mvn package` / `gradle build` —
        run inside the sandbox workspace, output fed to pick_runnable_jar."""
        return ["sh", "-c", "ls -1 target/*.jar build/libs/*.jar 2>/dev/null || true"]

    _NON_RUNNABLE_JAR_SUFFIXES = ("-sources.jar", "-javadoc.jar", "-plain.jar", "-tests.jar", "-test.jar")
    _NON_RUNNABLE_JAR_PREFIXES = ("original-",)

    @classmethod
    def pick_runnable_jar(cls, listing: str) -> str | None:
        """Exactly one runnable JAR from a `ls` listing, else None (honest
        NOT_ASSESSED — never a guess). Filters out sources/javadoc/tests
        jars, Gradle's `-plain.jar` (the non-fat jar), and Spring Boot's
        pre-repackage `original-*.jar`."""
        candidates: list[str] = []
        for raw in listing.splitlines():
            path = raw.strip()
            if not path or not path.endswith(".jar"):
                continue
            name = path.rsplit("/", 1)[-1]
            if any(name.endswith(sfx) for sfx in cls._NON_RUNNABLE_JAR_SUFFIXES):
                continue
            if any(name.startswith(pfx) for pfx in cls._NON_RUNNABLE_JAR_PREFIXES):
                continue
            candidates.append(path)
        return candidates[0] if len(candidates) == 1 else None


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

    def start_command(self, component: ProjectComponent, component_path: Path) -> list[str] | None:
        return None  # a static site is served by a web server, not "started" — see checks/static_assets.py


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
