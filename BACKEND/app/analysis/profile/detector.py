"""
ProjectProfileDetector — the "Project Understanding" layer described in
the Deployment Readiness product direction. Deterministic and
filesystem-only: every value is backed by a concrete file/content
match recorded in `evidence`, never guessed and never LLM-inferred.
Absence of a signal produces `None`/`ProjectType.UNKNOWN`, not a
fabricated default — the same "honest null" convention already used by
app/analysis/signals/aggregator.py.

Multi-component: a project isn't assumed to be one language. This
module finds every recognizable "component root" (the project root
itself, plus immediate subdirectories carrying their own manifest or
index.html) and profiles each one independently, reusing every
per-signal detection function below UNCHANGED — they already take a
scoped `files: list[Path]`, so scoping them to one component's subtree
instead of the whole upload required no rewrite of the detection logic
itself, only a new top-level orchestration
(ProjectProfileDetector.detect()). A single-component project (still
the overwhelming common case) produces exactly one ComponentResult and
the project-level rollup mirrors it exactly, so existing single-language
behavior is unchanged byte-for-byte.

Runs once per uploaded archive, independent of and before the existing
validation pipeline (app/worker/tasks.py's `run_pipeline` chain) — it
does not replace, gate, or feed into Phase 9 scoring in this phase.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.models.enums import ComponentRole, DetectionConfidence, ProjectType

DETECTOR_VERSION = "v2"

_IGNORED_DIR_NAMES = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    "target",
    ".next",
    ".pytest_cache",
    ".mypy_cache",
    ".tox",
    "site-packages",
    ".gradle",
    ".mvn",
}

_EXTENSION_LANGUAGES = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".go": "Go",
    ".rb": "Ruby",
    ".java": "Java",
    ".rs": "Rust",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
}

# Manifest/build-file names that mark a directory as a component root —
# used both for the project root itself and for scanning immediate
# subdirectories. Order doesn't matter here; it's a membership check.
_COMPONENT_ROOT_MARKERS = {
    "pyproject.toml",
    "requirements.txt",
    "Pipfile",
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "go.mod",
    "Gemfile",
}
_MAX_SUBDIRECTORY_COMPONENT_DEPTH = 1  # project root (0) + one level down

# Source files scanned for import-statement evidence, per language — kept
# small and bounded so a large real-world upload can't turn detection
# into an unbounded full-tree content scan.
_MAX_SOURCE_FILES_SCANNED = 200


@dataclass
class EvidenceItem:
    property: str
    value: str | None
    confidence: DetectionConfidence
    evidence: list[str]


@dataclass
class ComponentResult:
    """One detected component (e.g. "the frontend", "the backend") —
    everything a single-language project's profile used to carry
    directly now lives here, one instance per component. See
    app/models/project_component.py for the persisted shape."""

    role: ComponentRole
    root_path: str  # "" for the project root itself, else e.g. "frontend"
    primary_language: str | None
    detected_languages: list[str]
    framework: str | None
    project_type: ProjectType
    entry_point: str | None
    dependency_manifest: str | None
    test_framework: str | None
    build_system: str | None
    package_manager: str | None
    evidence: list[EvidenceItem] = field(default_factory=list)


@dataclass
class ProjectProfileResult:
    # Project-level rollup — mirrors the single component's fields when
    # there's exactly one (the common case, and how every existing
    # caller/test already expects this to behave). Left None/generic
    # when there are 2+ meaningfully distinct components, since a
    # single value would misrepresent a multi-component project.
    primary_language: str | None
    detected_languages: list[str]
    framework: str | None
    project_type: ProjectType
    entry_point: str | None
    dependency_manifest: str | None
    test_framework: str | None
    build_system: str | None
    package_manager: str | None
    docker_detected: bool
    deployment_config_detected: bool
    environment_variables_detected: bool
    detection_confidence: DetectionConfidence
    components: list[ComponentResult] = field(default_factory=list)
    evidence: list[EvidenceItem] = field(default_factory=list)
    detector_version: str = DETECTOR_VERSION


def _iter_files(root: Path) -> list[Path]:
    files = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _IGNORED_DIR_NAMES for part in path.relative_to(root).parts[:-1]):
            continue
        files.append(path)
    return files


def _find_first(files: list[Path], scope_root: Path, *names: str) -> Path | None:
    """First match for any of `names` (by filename) within `files`,
    shallowest path first relative to `scope_root`, then alphabetical —
    deterministic, not "whichever the OS happens to list first"."""
    name_set = {n.lower() for n in names}
    candidates = sorted(
        (f for f in files if f.name.lower() in name_set),
        key=lambda f: (len(f.relative_to(scope_root).parts), str(f)),
    )
    return candidates[0] if candidates else None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _rel(path: Path, project_path: Path) -> str:
    """POSIX-style relative path string, always relative to the whole
    project (not a component root) — Path.relative_to() keeps the
    OS-native separator, which would make evidence backslash-separated
    on Windows dev machines while staying forward-slash on Linux (where
    this actually runs in production). Always normalize so the
    persisted/serialized value is stable regardless of the OS running
    the detector."""
    return path.relative_to(project_path).as_posix()


def _contains_word(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE) is not None


def _detect_languages(files: list[Path]) -> tuple[str | None, list[str]]:
    counts: dict[str, int] = {}
    for f in files:
        lang = _EXTENSION_LANGUAGES.get(f.suffix.lower())
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    if not counts:
        return None, []
    detected = sorted(counts)
    max_count = max(counts.values())
    # Deterministic tie-break: alphabetically first among languages with
    # the highest file count.
    primary = sorted(lang for lang, c in counts.items() if c == max_count)[0]
    return primary, detected


def _detect_dependency_manifest(
    files: list[Path], project_path: Path, primary_language: str | None
) -> tuple[Path | None, list[str]]:
    by_language = {
        "Python": ["pyproject.toml", "requirements.txt", "Pipfile"],
        "TypeScript": ["package.json"],
        "JavaScript": ["package.json"],
        "Java": ["pom.xml", "build.gradle", "build.gradle.kts"],
        "Go": ["go.mod"],
        "Ruby": ["Gemfile"],
    }
    candidates = by_language.get(primary_language, [])
    for name in candidates:
        match = _find_first(files, project_path, name)
        if match:
            return match, [f"{_rel(match, project_path)} found"]
    # Fall back to any recognized manifest, in case primary_language
    # detection disagreed with what's actually declared as a dependency
    # set (e.g. a Python project with a stray .js config file).
    all_names = [
        "pyproject.toml",
        "requirements.txt",
        "Pipfile",
        "package.json",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "go.mod",
        "Gemfile",
    ]
    for name in all_names:
        match = _find_first(files, project_path, name)
        if match:
            return match, [f"{_rel(match, project_path)} found"]
    return None, []


def _detect_package_manager(files: list[Path], project_path: Path) -> tuple[str | None, list[str]]:
    lockfiles = [
        ("package-lock.json", "npm"),
        ("yarn.lock", "yarn"),
        ("pnpm-lock.yaml", "pnpm"),
    ]
    for filename, manager in lockfiles:
        match = _find_first(files, project_path, filename)
        if match:
            return manager, [f"{_rel(match, project_path)} found"]
    return None, []


_PY_FRAMEWORK_RULES = [
    ("Django", "django"),
    ("FastAPI", "fastapi"),
    ("Flask", "flask"),
]
_JS_FRAMEWORK_RULES = [
    ("Next.js", "next"),
    ("Express", "express"),
    ("React", "react"),
    ("Vue", "vue"),
]
_JAVA_FRAMEWORK_RULES = [
    ("Spring Boot", "spring-boot"),
]


def _scan_source_imports(files: list[Path], extensions: set[str], needle: str) -> Path | None:
    scanned = 0
    for f in files:
        if f.suffix.lower() not in extensions:
            continue
        if scanned >= _MAX_SOURCE_FILES_SCANNED:
            break
        scanned += 1
        text = _read_text(f)
        if _contains_word(text, needle) and ("import" in text.lower() or "require" in text.lower()):
            return f
    return None


def _detect_framework(
    files: list[Path],
    project_path: Path,
    primary_language: str | None,
    manifest_path: Path | None,
) -> tuple[str | None, list[str]]:
    manifest_text = _read_text(manifest_path) if manifest_path else ""

    if primary_language == "Python":
        rules = _PY_FRAMEWORK_RULES
        extensions = {".py"}
    elif primary_language in ("JavaScript", "TypeScript"):
        rules = _JS_FRAMEWORK_RULES
        extensions = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
    elif primary_language == "Java":
        rules = _JAVA_FRAMEWORK_RULES
        extensions = {".java"}
    else:
        return None, []

    for name, needle in rules:
        evidence = []
        manifest_hit = manifest_path is not None and _contains_word(manifest_text, needle)
        if manifest_hit:
            evidence.append(f"{_rel(manifest_path, project_path)} references '{needle}'")
        source_hit = _scan_source_imports(files, extensions, needle)
        if source_hit:
            evidence.append(f"{_rel(source_hit, project_path)} imports '{needle}'")
        if evidence:
            return name, evidence

    return None, []


def _detect_entry_point(
    files: list[Path], project_path: Path, primary_language: str | None, manifest_path: Path | None
) -> tuple[str | None, list[str]]:
    if primary_language == "Python":
        match = _find_first(files, project_path, "main.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "__main__.py")
        if match:
            rel = _rel(match, project_path)
            return rel, [f"{rel} found"]
        return None, []

    if primary_language in ("JavaScript", "TypeScript") and manifest_path is not None:
        try:
            manifest = json.loads(_read_text(manifest_path))
        except (json.JSONDecodeError, TypeError):
            manifest = {}
        main_field = manifest.get("main") if isinstance(manifest, dict) else None
        if isinstance(main_field, str) and main_field:
            candidate = manifest_path.parent / main_field
            if candidate.exists():
                return _rel(candidate, project_path), [f"package.json \"main\" field points to {main_field}"]
        match = _find_first(
            files,
            project_path,
            "index.ts",
            "index.tsx",
            "index.js",
            "index.jsx",
            "main.ts",
            "main.tsx",
            "main.js",
            "main.jsx",
        )
        if match:
            rel = _rel(match, project_path)
            return rel, [f"{rel} found"]
        return None, []

    if primary_language == "Java":
        # A real Main-Class entry point requires parsing compiled
        # manifest/build config for the exact class name — out of scope
        # for a filesystem-only detector. `public static void main` is
        # real, cheap, deterministic evidence a runnable entry point
        # exists somewhere, without claiming to know exactly where.
        scanned = 0
        for f in files:
            if f.suffix != ".java":
                continue
            if scanned >= _MAX_SOURCE_FILES_SCANNED:
                break
            scanned += 1
            text = _read_text(f)
            if re.search(r"public\s+static\s+void\s+main\s*\(", text):
                rel = _rel(f, project_path)
                return rel, [f"{rel} declares a public static void main(...) method"]
        return None, []

    return None, []


def _detect_test_framework(
    files: list[Path], project_path: Path, primary_language: str | None, manifest_path: Path | None
) -> tuple[str | None, list[str]]:
    manifest_text = _read_text(manifest_path) if manifest_path else ""

    if primary_language == "Python":
        if manifest_path is not None and _contains_word(manifest_text, "pytest"):
            return "pytest", [f"{_rel(manifest_path, project_path)} references 'pytest'"]
        test_files = [f for f in files if f.suffix == ".py" and (f.name.startswith("test_") or f.name.endswith("_test.py"))]
        if not test_files:
            test_files = [f for f in files if f.parent.name == "tests" and f.suffix == ".py"]
        for f in test_files[:_MAX_SOURCE_FILES_SCANNED]:
            text = _read_text(f)
            if _contains_word(text, "pytest"):
                return "pytest", [f"{_rel(f, project_path)} imports pytest"]
            if "unittest" in text and _contains_word(text, "TestCase"):
                return "unittest", [f"{_rel(f, project_path)} uses unittest.TestCase"]
        return None, []

    if primary_language in ("JavaScript", "TypeScript") and manifest_path is not None:
        for name in ("vitest", "jest", "mocha"):
            if _contains_word(manifest_text, name):
                return name, [f"{_rel(manifest_path, project_path)} references '{name}'"]
        return None, []

    if primary_language == "Java" and manifest_path is not None:
        if _contains_word(manifest_text, "junit"):
            return "junit", [f"{_rel(manifest_path, project_path)} references 'junit'"]
        return None, []

    return None, []


def _detect_build_system(
    files: list[Path], project_path: Path, primary_language: str | None, manifest_path: Path | None
) -> tuple[str | None, list[str]]:
    if primary_language == "Python" and manifest_path is not None and manifest_path.name == "pyproject.toml":
        text = _read_text(manifest_path)
        if "[tool.poetry]" in text:
            return "poetry", [f"{_rel(manifest_path, project_path)} has [tool.poetry]"]
        if "setuptools" in text:
            return "setuptools", [f"{_rel(manifest_path, project_path)} references setuptools"]

    if primary_language in ("JavaScript", "TypeScript"):
        for pattern, name in (("vite.config", "vite"), ("webpack.config", "webpack"), ("next.config", "next")):
            match = next((f for f in files if f.name.startswith(pattern)), None)
            if match:
                return name, [f"{_rel(match, project_path)} found"]

    if primary_language == "Java" and manifest_path is not None:
        if manifest_path.name == "pom.xml":
            return "maven", [f"{_rel(manifest_path, project_path)} found"]
        if manifest_path.name in ("build.gradle", "build.gradle.kts"):
            return "gradle", [f"{_rel(manifest_path, project_path)} found"]

    return None, []


def _detect_docker(files: list[Path], project_path: Path) -> tuple[bool, list[str]]:
    match = _find_first(files, project_path, "Dockerfile")
    if match:
        return True, [f"{_rel(match, project_path)} found"]
    return False, []


_DEPLOYMENT_CONFIG_NAMES = [
    "docker-compose.yml",
    "docker-compose.yaml",
    "Procfile",
    "render.yaml",
    "fly.toml",
    "vercel.json",
    "netlify.toml",
    "app.yaml",
]


def _detect_deployment_config(files: list[Path], project_path: Path) -> tuple[bool, list[str]]:
    match = _find_first(files, project_path, *_DEPLOYMENT_CONFIG_NAMES)
    if match:
        return True, [f"{_rel(match, project_path)} found"]
    # Kubernetes manifests don't have a fixed filename — a YAML file
    # declaring a real `kind:` is the actual signal, not the name.
    for f in files:
        if f.suffix.lower() not in (".yml", ".yaml"):
            continue
        text = _read_text(f)
        if re.search(r"^kind:\s*(Deployment|Service|Ingress)\b", text, re.MULTILINE):
            return True, [f"{_rel(f, project_path)} declares a Kubernetes resource"]
    return False, []


def _detect_env_vars(files: list[Path], project_path: Path) -> tuple[bool, list[str]]:
    match = _find_first(files, project_path, ".env.example", ".env.sample", ".env")
    if match:
        return True, [f"{_rel(match, project_path)} found"]
    return False, []


_CLI_MARKERS = ("argparse", "click", "sys.argv")


def _has_cli_entry_point(files: list[Path], primary_language: str | None) -> Path | None:
    if primary_language != "Python":
        return None
    scanned = 0
    for f in files:
        if f.suffix != ".py":
            continue
        if scanned >= _MAX_SOURCE_FILES_SCANNED:
            break
        scanned += 1
        text = _read_text(f)
        if '__name__ == "__main__"' in text or "__name__ == '__main__'" in text:
            if any(marker in text for marker in _CLI_MARKERS):
                return f
    return None


def _is_library_package(files: list[Path], project_path: Path, manifest_path: Path | None) -> bool:
    if manifest_path is None or manifest_path.name not in ("pyproject.toml", "setup.py"):
        return False
    # A distributable package: a manifest declaring one, plus an actual
    # importable package directory (an __init__.py somewhere), and no
    # detected runnable entry point — that combination is the real signal,
    # not the manifest alone (an app can also ship a pyproject.toml).
    return any(f.name == "__init__.py" for f in files)


def _has_static_web_markers(files: list[Path], component_root: Path) -> Path | None:
    """A component root with its own index.html and no backend
    manifest at all — the plain "static website" case. Deliberately
    root-only (not recursive) so a nested demo/example HTML page deep
    in a Python project doesn't get misread as a second component."""
    for f in files:
        if f.parent == component_root and f.name.lower() == "index.html":
            return f
    return None


def _infer_project_type(
    *,
    framework: str | None,
    docker_detected: bool,
    files: list[Path],
    project_path: Path,
    component_root: Path,
    primary_language: str | None,
    manifest_path: Path | None,
    manifest_text: str,
) -> tuple[ProjectType, list[str]]:
    if framework in ("FastAPI", "Flask", "Django", "Express", "Spring Boot"):
        return ProjectType.WEB_API, [f"framework '{framework}' detected"]
    if framework in ("React", "Vue", "Next.js"):
        return ProjectType.WEB_APPLICATION, [f"framework '{framework}' detected"]

    if primary_language == "Python" and _contains_word(manifest_text, "celery"):
        return ProjectType.BACKGROUND_WORKER, ["dependency manifest references 'celery', no web framework detected"]

    cli_entry = _has_cli_entry_point(files, primary_language)
    if cli_entry:
        rel = _rel(cli_entry, project_path)
        return ProjectType.CLI_APPLICATION, [f"{rel} has a __main__ block using argparse/click/sys.argv"]

    if _is_library_package(files, project_path, manifest_path):
        return ProjectType.LIBRARY_PACKAGE, ["packaging manifest + __init__.py found, no runnable entry point detected"]

    if manifest_path is None:
        static_index = _has_static_web_markers(files, component_root)
        if static_index is not None:
            rel = _rel(static_index, project_path)
            return ProjectType.WEB_APPLICATION, [f"{rel} found, no backend manifest/framework detected — static website"]

    if docker_detected:
        return ProjectType.CONTAINERIZED_SERVICE, ["Dockerfile found, no other project-type signal detected"]

    return ProjectType.UNKNOWN, []


def _roll_up_confidence(
    primary_language: str | None, project_type: ProjectType, framework: str | None, docker_detected: bool
) -> DetectionConfidence:
    if primary_language is None:
        return DetectionConfidence.LOW
    if project_type is ProjectType.UNKNOWN:
        return DetectionConfidence.MEDIUM if primary_language else DetectionConfidence.LOW
    if framework is not None or docker_detected:
        return DetectionConfidence.HIGH
    return DetectionConfidence.MEDIUM


def _find_component_roots(project_path: Path, all_files: list[Path]) -> list[Path]:
    """The project root itself, plus any immediate subdirectory that
    carries its own manifest — bounded to one level deep so this stays
    fast and predictable rather than a full recursive component search.
    Deterministic order: root first, then subdirectories alphabetically."""
    roots = [project_path]
    seen_dirs: set[Path] = set()
    for f in all_files:
        rel_parts = f.relative_to(project_path).parts
        if len(rel_parts) < 2:
            continue  # file lives at the project root, not a subdirectory
        subdir = project_path / rel_parts[0]
        if subdir in seen_dirs:
            continue
        # len(rel_parts) == 2 means "marker file sits directly inside an
        # immediate subdirectory of the project root" — exactly the one
        # level of depth _MAX_SUBDIRECTORY_COMPONENT_DEPTH allows.
        if f.name in _COMPONENT_ROOT_MARKERS and len(rel_parts) == 2:
            # Marker file sits directly inside this immediate subdirectory.
            roots.append(subdir)
            seen_dirs.add(subdir)
        elif f.name.lower() == "index.html" and len(rel_parts) == 2:
            roots.append(subdir)
            seen_dirs.add(subdir)
    # Stable, deterministic ordering: root first, then alphabetical.
    return [project_path] + sorted(set(roots) - {project_path}, key=lambda p: p.name)


def _assign_role(project_type: ProjectType) -> ComponentRole:
    if project_type == ProjectType.WEB_APPLICATION:
        return ComponentRole.FRONTEND
    if project_type in (ProjectType.WEB_API, ProjectType.BACKGROUND_WORKER, ProjectType.CONTAINERIZED_SERVICE, ProjectType.CLI_APPLICATION):
        return ComponentRole.BACKEND
    if project_type == ProjectType.LIBRARY_PACKAGE:
        return ComponentRole.LIBRARY
    return ComponentRole.UNKNOWN


class ProjectProfileDetector:
    def detect(self, project_path: Path) -> ProjectProfileResult:
        all_files = _iter_files(project_path)

        docker_detected, _ = _detect_docker(all_files, project_path)
        deployment_config_detected, _ = _detect_deployment_config(all_files, project_path)
        environment_variables_detected, _ = _detect_env_vars(all_files, project_path)

        component_roots = _find_component_roots(project_path, all_files)
        components: list[ComponentResult] = []
        all_evidence: list[EvidenceItem] = []

        for root in component_roots:
            component, component_evidence = self._detect_component(
                root, project_path, all_files, docker_detected, component_roots
            )
            if component is None:
                continue  # nothing recognizable at this root at all
            components.append(component)
            all_evidence.extend(component_evidence)

        if not components:
            # Nothing recognizable anywhere — still return one honestly
            # empty component so downstream code (plan generator) has a
            # single, predictable shape to iterate, matching the
            # "unknown project" behavior this detector already had.
            components.append(
                ComponentResult(
                    role=ComponentRole.UNKNOWN,
                    root_path="",
                    primary_language=None,
                    detected_languages=[],
                    framework=None,
                    project_type=ProjectType.UNKNOWN,
                    entry_point=None,
                    dependency_manifest=None,
                    test_framework=None,
                    build_system=None,
                    package_manager=None,
                    evidence=[],
                )
            )

        record = lambda prop, value, conf, ev: all_evidence.append(  # noqa: E731
            EvidenceItem(property=prop, value=str(value) if value is not None else None, confidence=conf, evidence=ev)
        )
        record(
            "docker_detected",
            docker_detected,
            DetectionConfidence.HIGH if docker_detected else DetectionConfidence.LOW,
            ["Dockerfile found"] if docker_detected else ["no Dockerfile found"],
        )
        record(
            "deployment_config_detected",
            deployment_config_detected,
            DetectionConfidence.HIGH if deployment_config_detected else DetectionConfidence.LOW,
            ["deployment configuration found"] if deployment_config_detected else ["no deployment configuration found"],
        )
        record(
            "environment_variables_detected",
            environment_variables_detected,
            DetectionConfidence.HIGH if environment_variables_detected else DetectionConfidence.LOW,
            [".env/.env.example found"] if environment_variables_detected else ["no .env/.env.example found"],
        )
        record(
            "components",
            f"{len(components)} component(s)",
            DetectionConfidence.HIGH,
            [f"{c.root_path or '(root)'}: {c.primary_language or 'unknown'}" for c in components],
        )

        if len(components) == 1:
            solo = components[0]
            project_type = solo.project_type
            primary_language = solo.primary_language
            detected_languages = solo.detected_languages
            framework = solo.framework
            entry_point = solo.entry_point
            dependency_manifest = solo.dependency_manifest
            test_framework = solo.test_framework
            build_system = solo.build_system
            package_manager = solo.package_manager
            confidence = _roll_up_confidence(primary_language, project_type, framework, docker_detected)
        else:
            project_type = ProjectType.FULL_STACK
            backend = next((c for c in components if c.role == ComponentRole.BACKEND), None)
            primary_component = backend or components[0]
            primary_language = primary_component.primary_language
            detected_languages = sorted({lang for c in components for lang in c.detected_languages})
            # A single framework/entry-point/manifest value would
            # misrepresent a multi-component project — left honestly
            # None at the rollup level; app/models/project_component.py
            # carries the real per-component values.
            framework = None
            entry_point = None
            dependency_manifest = None
            test_framework = None
            build_system = None
            package_manager = None
            confidence = DetectionConfidence.HIGH if len(components) >= 2 else DetectionConfidence.MEDIUM

        return ProjectProfileResult(
            primary_language=primary_language,
            detected_languages=detected_languages,
            framework=framework,
            project_type=project_type,
            entry_point=entry_point,
            dependency_manifest=dependency_manifest,
            test_framework=test_framework,
            build_system=build_system,
            package_manager=package_manager,
            docker_detected=docker_detected,
            deployment_config_detected=deployment_config_detected,
            environment_variables_detected=environment_variables_detected,
            detection_confidence=confidence,
            components=components,
            evidence=all_evidence,
        )

    def _detect_component(
        self,
        root: Path,
        project_path: Path,
        all_files: list[Path],
        docker_detected: bool,
        component_roots: list[Path],
    ) -> tuple[ComponentResult | None, list[EvidenceItem]]:
        # Component roots are always either the project root itself or a
        # subdirectory exactly one level below it (_find_component_roots
        # never nests further) — so subdirectory components are always
        # disjoint from each other and need no exclusion logic at all.
        # Only the project-root pseudo-component can accidentally swallow
        # every subdirectory's files (since project_path is technically
        # an ancestor of everything), so it's the only case that needs to
        # exclude files claimed by a more specific subdirectory root.
        if root == project_path:
            subdirectory_roots = [r for r in component_roots if r != project_path]
            files = [
                f
                for f in all_files
                if not any(other in f.parents or f.parent == other for other in subdirectory_roots)
            ]
        else:
            files = [f for f in all_files if root in f.parents or f.parent == root]
        evidence: list[EvidenceItem] = []
        root_path = "" if root == project_path else str(root.relative_to(project_path).as_posix())

        def record(prop: str, value, conf: DetectionConfidence, ev: list[str]) -> None:
            tagged_prop = f"{root_path}:{prop}" if root_path else prop
            evidence.append(
                EvidenceItem(property=tagged_prop, value=str(value) if value is not None else None, confidence=conf, evidence=ev)
            )

        primary_language, detected_languages = _detect_languages(files)

        manifest_path, manifest_ev = _detect_dependency_manifest(files, project_path, primary_language)
        manifest_text = _read_text(manifest_path) if manifest_path else ""
        dependency_manifest = _rel(manifest_path, project_path) if manifest_path else None

        static_index = None if manifest_path else _has_static_web_markers(files, root)

        if primary_language is None and static_index is None:
            # Nothing recognizable at this root at all — not a component.
            return None, []

        record("primary_language", primary_language, DetectionConfidence.HIGH if primary_language else DetectionConfidence.LOW, [f"{lang} files found" for lang in detected_languages] or ["no recognized source files found"])
        record("dependency_manifest", dependency_manifest, DetectionConfidence.HIGH if manifest_path else DetectionConfidence.LOW, manifest_ev or ["no recognized dependency manifest found"])

        framework, framework_ev = _detect_framework(files, project_path, primary_language, manifest_path)
        record("framework", framework, DetectionConfidence.HIGH if framework_ev else DetectionConfidence.LOW, framework_ev or ["no known framework signature found"])

        entry_point, entry_ev = _detect_entry_point(files, project_path, primary_language, manifest_path)
        record("entry_point", entry_point, DetectionConfidence.HIGH if entry_ev else DetectionConfidence.LOW, entry_ev or ["no recognized entry point found"])

        test_framework, test_ev = _detect_test_framework(files, project_path, primary_language, manifest_path)
        record("test_framework", test_framework, DetectionConfidence.HIGH if test_ev else DetectionConfidence.LOW, test_ev or ["no test framework signature found"])

        build_system, build_ev = _detect_build_system(files, project_path, primary_language, manifest_path)
        record("build_system", build_system, DetectionConfidence.HIGH if build_ev else DetectionConfidence.LOW, build_ev or ["no build system signature found"])

        package_manager, pm_ev = _detect_package_manager(files, project_path)
        record("package_manager", package_manager, DetectionConfidence.HIGH if pm_ev else DetectionConfidence.LOW, pm_ev or ["no lockfile found"])

        project_type, type_ev = _infer_project_type(
            framework=framework,
            docker_detected=docker_detected,
            files=files,
            project_path=project_path,
            component_root=root,
            primary_language=primary_language,
            manifest_path=manifest_path,
            manifest_text=manifest_text,
        )
        record("project_type", project_type.value, DetectionConfidence.HIGH if type_ev else DetectionConfidence.LOW, type_ev or ["no project-type signal matched"])

        if static_index is not None:
            # A real index.html with no backend manifest is a static
            # website — HTML is the defining language regardless of
            # which extension happened to win the raw file-count
            # tie-break (e.g. one .css file alphabetically outranking
            # one .html file means nothing here).
            primary_language = "HTML"
            detected_languages = sorted(set(detected_languages) | {"HTML"})

        component = ComponentResult(
            role=_assign_role(project_type),
            root_path=root_path,
            primary_language=primary_language,
            detected_languages=detected_languages,
            framework=framework,
            project_type=project_type,
            entry_point=entry_point,
            dependency_manifest=dependency_manifest,
            test_framework=test_framework,
            build_system=build_system,
            package_manager=package_manager,
            evidence=evidence,
        )
        return component, evidence
