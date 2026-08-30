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

DETECTOR_VERSION = "v3"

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
    start_command: str | None = None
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
    ("Starlette", "starlette"),
    ("Sanic", "sanic"),
    ("aiohttp", "aiohttp"),
    ("Tornado", "tornado"),
    ("Quart", "quart"),
    ("Falcon", "falcon"),
    ("Bottle", "bottle"),
    ("Pyramid", "pyramid"),
]
_JS_FRAMEWORK_RULES = [
    ("Next.js", "next"),
    ("NestJS", "@nestjs/core"),
    ("Express", "express"),
    ("Fastify", "fastify"),
    ("Koa", "koa"),
    ("Hapi", "@hapi/hapi"),
    ("Restify", "restify"),
    ("React", "react"),
    ("Vue", "vue"),
    ("Svelte", "svelte"),
]
_JAVA_FRAMEWORK_RULES = [
    ("Spring Boot", "spring-boot"),
    ("Quarkus", "io.quarkus"),
    ("Micronaut", "io.micronaut"),
    ("Javalin", "io.javalin"),
    ("Dropwizard", "io.dropwizard"),
    ("Spark", "com.sparkjava"),
    ("Helidon", "io.helidon"),
    ("Vert.x", "io.vertx"),
]

# Frameworks whose presence means "this component is an HTTP service"
# (as opposed to a frontend build or a plain library).
_HTTP_SERVICE_FRAMEWORKS = {
    "Django",
    "FastAPI",
    "Flask",
    "Starlette",
    "Sanic",
    "aiohttp",
    "Tornado",
    "Quart",
    "Falcon",
    "Bottle",
    "Pyramid",
    "NestJS",
    "Express",
    "Fastify",
    "Koa",
    "Hapi",
    "Restify",
    "Spring Boot",
    "Quarkus",
    "Micronaut",
    "Javalin",
    "Dropwizard",
    "Spark",
    "Helidon",
    "Vert.x",
}
_FRONTEND_FRAMEWORKS = {"React", "Vue", "Next.js", "Svelte"}

# WSGI/ASGI servers — their presence in a Python manifest is strong
# evidence the project is deployed as an HTTP service even when the app
# framework itself wasn't recognised.
_PY_HTTP_SERVERS = ("gunicorn", "uvicorn", "hypercorn", "waitress", "daphne")

# HTTP-listener call signatures — an OS-independent, framework-agnostic
# signal that source code actually starts a server. Deliberately narrow
# (real bind/listen calls), not "the file mentions http".
_PY_LISTEN_PATTERNS = (
    r"\.run\s*\(",  # app.run(...) — Flask/Bottle/Dash/etc.
    r"\.run_app\s*\(",  # aiohttp web.run_app(...)
    r"serve_forever\s*\(",  # http.server / socketserver
    r"HTTPServer\s*\(",
    r"run_simple\s*\(",  # werkzeug
    r"uvicorn\.run\s*\(",
    r"\.serve\s*\(",  # hypercorn / others
)
_JS_LISTEN_PATTERNS = (
    r"\.listen\s*\(",  # app.listen(port) — Express/Koa/Fastify/http
    r"createServer\s*\(",  # http.createServer / https.createServer
)
# Real Java HTTP-server constructs — an OS/framework-independent signal
# that source actually exposes an HTTP endpoint. Deliberately concrete
# code patterns (a listener call, a controller annotation, an
# HttpHandler), never the substring "HTTP" appearing in a comment.
_JAVA_LISTEN_PATTERNS = (
    r"com\.sun\.net\.httpserver",  # JDK built-in HttpServer
    r"HttpServer\.create\s*\(",
    r"implements\s+HttpHandler\b",
    r"Javalin\.create\s*\(",
    r"\bSpark\.(get|post|put|delete|port|staticFiles)\s*\(",  # Spark Java
    r"@RestController\b",  # Spring MVC
    r"@RequestMapping\b",
    r"@Controller\b",
    r"@Path\s*\(",  # JAX-RS (Jersey/RESTEasy/Quarkus/Micronaut)
    r"@ServerEndpoint\b",  # JSR-356 websocket endpoint
    r"new\s+ServerSocket\s*\(",
    r"Vertx\.vertx\s*\(",
    r"createHttpServer\s*\(",  # Vert.x
)
# Manifest dependency markers for HTTP surfaces with no recognised
# framework NAME (embedded servers / servlet containers).
_JAVA_HTTP_DEPENDENCY_MARKERS = (
    "javax.servlet",
    "jakarta.servlet",
    "org.eclipse.jetty",
    "tomcat-embed-core",
    "grizzly-http-server",
    "undertow-core",
    "nanohttpd",
    "spark-core",  # com.sparkjava:spark-core (also covered by the framework rule)
)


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


def _scan_source_for_regex(files: list[Path], extensions: set[str], patterns: tuple[str, ...]) -> tuple[Path, str] | None:
    """First source file matching any of `patterns` (compiled regexes),
    returned with the matched pattern — used to detect real HTTP-listener
    calls without depending on a named framework."""
    compiled = [re.compile(p) for p in patterns]
    scanned = 0
    for f in files:
        if f.suffix.lower() not in extensions:
            continue
        if scanned >= _MAX_SOURCE_FILES_SCANNED:
            break
        scanned += 1
        text = _read_text(f)
        for rx in compiled:
            if rx.search(text):
                return f, rx.pattern
    return None


def _detect_procfile_web_command(files: list[Path], project_path: Path) -> tuple[str | None, list[str]]:
    """A `Procfile` `web:` line is the canonical, explicit "how do you
    start this as a web service" declaration — Heroku/Render/Railway/etc.
    all read it. Returns the command after `web:` verbatim."""
    procfile = _find_first(files, project_path, "Procfile")
    if procfile is None:
        return None, []
    for line in _read_text(procfile).splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("web:"):
            command = stripped[4:].strip()
            if command:
                return command, [f"{_rel(procfile, project_path)} declares `web: {command}`"]
    return None, []


def _package_json_scripts(manifest_path: Path | None) -> dict:
    if manifest_path is None or manifest_path.name != "package.json":
        return {}
    try:
        data = json.loads(_read_text(manifest_path))
    except (json.JSONDecodeError, TypeError):
        return {}
    scripts = data.get("scripts") if isinstance(data, dict) else None
    return scripts if isinstance(scripts, dict) else {}


def _package_json_dependency_names(manifest_path: Path | None) -> set[str]:
    """Every declared dependency name (runtime + dev + peer + optional).
    An *exact* dependency key — not a substring match on the raw manifest
    text — so `eslint-config-next` / `next-themes` don't read as a
    dependency on `next` itself."""
    if manifest_path is None or manifest_path.name != "package.json":
        return set()
    try:
        data = json.loads(_read_text(manifest_path))
    except (json.JSONDecodeError, TypeError):
        return set()
    if not isinstance(data, dict):
        return set()
    names: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            names.update(str(k) for k in section)
    return names


# JS frameworks that define the whole project's structure and build — a
# bare `import … from "next"` somewhere in source (a carousel lib re-export,
# a stray type import) is NOT enough to classify a project as one of these.
# They require real structural evidence: their own config file, or an exact
# manifest dependency entry.
_STRUCTURAL_JS_FRAMEWORKS = {
    "Next.js": {"config_prefixes": ("next.config",), "dependency": "next"},
}

# Config files that positively identify a browser-bundler SPA. When one of
# these is present and there's no structural framework config, an
# incidental "next" import must not win.
_SPA_BUNDLER_CONFIG_PREFIXES = ("vite.config", "webpack.config", "craco.config", "parcel")


def _has_structural_framework_evidence(
    framework: str,
    files: list[Path],
    project_path: Path,
    manifest_path: Path | None,
) -> list[str]:
    """Evidence that `framework` (a _STRUCTURAL_JS_FRAMEWORKS entry) genuinely
    owns this project — its config file or an exact manifest dependency.
    Empty list ⇒ not enough evidence, the match should be rejected."""
    spec = _STRUCTURAL_JS_FRAMEWORKS[framework]
    evidence: list[str] = []
    config = next(
        (f for f in files if any(f.name.startswith(p) for p in spec["config_prefixes"])),
        None,
    )
    if config is not None:
        evidence.append(f"{_rel(config, project_path)} found")
    if spec["dependency"] in _package_json_dependency_names(manifest_path):
        evidence.append(f"{_rel(manifest_path, project_path)} declares a '{spec['dependency']}' dependency")
    return evidence


def _detect_http_service(
    files: list[Path],
    project_path: Path,
    primary_language: str | None,
    framework: str | None,
    manifest_text: str,
    manifest_path: Path | None,
    procfile_command: str | None,
) -> tuple[bool, list[str]]:
    """Evidence-based "is this component an HTTP service?" — independent
    of whether its framework name was recognised. Never infers a server
    merely from the language being Python/JS."""
    evidence: list[str] = []

    if framework in _HTTP_SERVICE_FRAMEWORKS:
        evidence.append(f"HTTP framework '{framework}' detected")

    if procfile_command and any(s in procfile_command for s in ("gunicorn", "uvicorn", "node ", "npm", "python", "flask", "serve", "http")):
        evidence.append("Procfile declares a `web:` process")

    if primary_language == "Python":
        for server in _PY_HTTP_SERVERS:
            if manifest_path is not None and _contains_word(manifest_text, server):
                evidence.append(f"{_rel(manifest_path, project_path)} depends on '{server}' (a WSGI/ASGI server)")
                break
        hit = _scan_source_for_regex(files, {".py"}, _PY_LISTEN_PATTERNS)
        if hit:
            evidence.append(f"{_rel(hit[0], project_path)} calls a server start method ({hit[1]})")

    if primary_language in ("JavaScript", "TypeScript"):
        scripts = _package_json_scripts(manifest_path)
        for name in ("start", "serve"):
            val = scripts.get(name)
            if isinstance(val, str) and val.strip() and val.strip() not in ("react-scripts start", "vite"):
                evidence.append(f"{_rel(manifest_path, project_path)} has a '{name}' script")
                break
        hit = _scan_source_for_regex(files, {".js", ".mjs", ".cjs", ".ts"}, _JS_LISTEN_PATTERNS)
        if hit:
            evidence.append(f"{_rel(hit[0], project_path)} starts an HTTP listener ({hit[1]})")

    if primary_language == "Java":
        for marker in _JAVA_HTTP_DEPENDENCY_MARKERS:
            if manifest_path is not None and _contains_word(manifest_text, marker):
                evidence.append(f"{_rel(manifest_path, project_path)} depends on '{marker}' (an HTTP/servlet surface)")
                break
        if _find_first(files, project_path, "web.xml") is not None:
            evidence.append("web.xml servlet deployment descriptor found")
        hit = _scan_source_for_regex(files, {".java"}, _JAVA_LISTEN_PATTERNS)
        if hit:
            evidence.append(f"{_rel(hit[0], project_path)} exposes an HTTP endpoint ({hit[1]})")

    return bool(evidence), evidence


def _detect_start_command(
    files: list[Path],
    project_path: Path,
    primary_language: str | None,
    framework: str | None,
    entry_point: str | None,
    manifest_path: Path | None,
    package_manager: str | None,
    is_http_service: bool,
    procfile_command: str | None,
) -> tuple[str | None, list[str]]:
    """A single, evidence-backed command AIRS would use to start this
    component. None when nothing safe can be determined — the startup
    check then reports NOT_ASSESSED rather than guessing."""
    if procfile_command:
        return procfile_command, [f"from Procfile `web:` — `{procfile_command}`"]

    if primary_language in ("JavaScript", "TypeScript"):
        scripts = _package_json_scripts(manifest_path)
        runner = {"yarn": "yarn", "pnpm": "pnpm"}.get(package_manager or "", "npm")
        for name in ("start", "serve"):
            if isinstance(scripts.get(name), str) and scripts[name].strip():
                cmd = f"{runner} {name}" if runner != "npm" or name == "start" else f"npm run {name}"
                return cmd, [f"package.json `{name}` script"]
        if is_http_service and entry_point:
            rel = _component_relative(entry_point, project_path, files)
            return f"node {rel}", [f"node entry point `{rel}` (HTTP listener detected)"]
        return None, []

    if primary_language == "Python" and is_http_service and entry_point:
        rel = _component_relative(entry_point, project_path, files)
        # Prefer a gunicorn/uvicorn command only when a Procfile or an
        # explicit ASGI/WSGI module is knowable — otherwise `python <entry>`
        # (works when the entry point starts its own server under
        # `if __name__ == "__main__":`).
        return f"python {rel}", [f"python entry point `{rel}` (HTTP service detected)"]

    return None, []


def _component_relative(entry_point: str, project_path: Path, files: list[Path]) -> str:
    """entry_point is project-relative; for a subdirectory component the
    start command runs scoped to that subdirectory, so strip the leading
    component-root segment when the entry lives under one."""
    parts = Path(entry_point).parts
    if len(parts) > 1 and (project_path / parts[0]).is_dir():
        # Only strip if some sibling marker confirms parts[0] is a real
        # component root; otherwise keep the path as-is.
        if any(f.name in _COMPONENT_ROOT_MARKERS and f.relative_to(project_path).parts[:1] == (parts[0],) for f in files):
            return str(Path(*parts[1:]).as_posix())
    return entry_point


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

    # A browser-bundler SPA config (Vite/webpack/CRA/Parcel) with no
    # structural-framework config alongside it: an incidental `import
    # "next"` in source must not classify the project as Next.js. Detected
    # once here so the per-rule loop can consult it.
    has_spa_bundler_config = any(
        f.name.startswith(p) for f in files for p in _SPA_BUNDLER_CONFIG_PREFIXES
    )

    for name, needle in rules:
        evidence = []
        manifest_hit = manifest_path is not None and _contains_word(manifest_text, needle)
        if manifest_hit:
            evidence.append(f"{_rel(manifest_path, project_path)} references '{needle}'")
        source_hit = _scan_source_imports(files, extensions, needle)
        if source_hit:
            evidence.append(f"{_rel(source_hit, project_path)} imports '{needle}'")
        if not evidence:
            continue

        # Structural frameworks (Next.js) must be backed by their own
        # config file or an exact manifest dependency — never by a bare
        # source import or a loose word match on the manifest text.
        if name in _STRUCTURAL_JS_FRAMEWORKS:
            spec = _STRUCTURAL_JS_FRAMEWORKS[name]
            has_own_config = any(f.name.startswith(p) for f in files for p in spec["config_prefixes"])
            structural = _has_structural_framework_evidence(name, files, project_path, manifest_path)
            if not structural:
                continue
            # A browser-bundler SPA that merely lists this framework as a
            # dependency is still a SPA — require the framework's own
            # config file before letting it override the bundler.
            if has_spa_bundler_config and not has_own_config:
                continue
            return name, structural

        return name, evidence

    return None, []


def _detect_entry_point(
    files: list[Path], project_path: Path, primary_language: str | None, manifest_path: Path | None
) -> tuple[str | None, list[str]]:
    if primary_language == "Python":
        match = _find_first(
            files, project_path, "main.py", "app.py", "server.py", "manage.py", "wsgi.py", "asgi.py", "__main__.py"
        )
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
        # The `start` / `dev` script is the authoritative "how to run
        # this" answer — parse a `node <file>` out of it.
        scripts = manifest.get("scripts", {}) if isinstance(manifest, dict) else {}
        for script_name in ("start", "dev"):
            script = scripts.get(script_name) if isinstance(scripts, dict) else None
            if isinstance(script, str):
                m = re.search(r"\bnode\s+(?:--[\w-]+\s+)*([\w./-]+\.[cm]?[jt]sx?)\b", script)
                if m:
                    candidate = manifest_path.parent / m.group(1)
                    if candidate.exists():
                        return _rel(candidate, project_path), [
                            f'package.json "{script_name}" script runs `node {m.group(1)}`'
                        ]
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
            "server.ts",
            "server.js",
            "app.ts",
            "app.js",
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


# M3-A: recognised JS/TS build tooling, keyed by a token that appears in
# the package.json `build` script. Order matters — the first match wins,
# so more specific tokens (`react-scripts`, `next`) precede generic ones.
_JS_BUILD_SCRIPT_TOOLS: tuple[tuple[str, str], ...] = (
    ("react-scripts build", "react-scripts"),
    ("next build", "next"),
    ("vite build", "vite"),
    ("nuxt build", "vite"),  # nuxt uses vite under the hood; treated as a browser bundler build
    ("ng build", "webpack"),  # Angular CLI — a browser bundler build
    ("webpack", "webpack"),
    ("rollup", "rollup"),
    ("parcel build", "parcel"),
    ("esbuild", "esbuild"),
    ("tsup", "tsup"),
    ("swc ", "swc"),
    ("tsc", "tsc"),
)


def _classify_js_build_script(
    manifest_path: Path | None, project_path: Path
) -> tuple[str | None, list[str]]:
    """Inspect package.json's `build` script and name the tool it runs.
    Returns (None, []) when there is no non-trivial build script — a
    plain Node service legitimately has no build step, and AIRS must not
    manufacture one. `"node-script"` is the honest answer for a real but
    unrecognised build command (AIRS will still run it verbatim through
    the project's own package manager)."""
    scripts = _package_json_scripts(manifest_path)
    raw = scripts.get("build")
    if not isinstance(raw, str) or not raw.strip():
        return None, []
    script = raw.strip()
    rel = _rel(manifest_path, project_path) if manifest_path else "package.json"
    for token, tool in _JS_BUILD_SCRIPT_TOOLS:
        if token in script:
            return tool, [f"{rel} `build` script runs `{script}` → {tool}"]
    return "node-script", [f"{rel} declares a `build` script (`{script}`)"]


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
        # M3-A: no bundler config file, but the project's own package.json
        # may still declare a real `build` script (a TypeScript Node
        # service with `tsc`, a Vite app whose config is inlined, etc.).
        # Classify it from the script text rather than assuming there is
        # no build step — or assuming `npm run build` always exists.
        script_tool, script_ev = _classify_js_build_script(manifest_path, project_path)
        if script_tool is not None:
            return script_tool, script_ev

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
    # A bare `.env` is never extracted (it holds secret values — see
    # app/analysis/extraction.py), so only the documentation templates
    # are consulted here.
    match = _find_first(files, project_path, ".env.example", ".env.sample", ".env.template", ".env.dist")
    if match:
        return True, [f"{_rel(match, project_path)} found"]
    return False, []


_CLI_MARKERS = ("argparse", "click", "sys.argv")

_JAVA_MAIN = re.compile(r"public\s+static\s+void\s+main\s*\(")
# Signals that a `public static void main` file is actually a SERVICE
# bootstrap, not a CLI — used to keep a web app from being misread as a
# CLI just because it has a main().
_JAVA_SERVICE_BOOTSTRAP = re.compile(
    r"SpringApplication\.run\s*\(|Javalin\.create\s*\(|\bSpark\.(get|post|port|awaitInitialization)\s*\(|"
    r"Micronaut\.(run|build)\s*\(|Quarkus|io\.helidon|HttpServer\.create\s*\(|Vertx\.vertx\s*\("
)


def _has_cli_entry_point(files: list[Path], primary_language: str | None) -> Path | None:
    if primary_language == "Python":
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

    if primary_language == "Java":
        # A real `public static void main` file whose body is not a
        # service bootstrap. Framework detection (Spring Boot/Javalin/…)
        # and _detect_http_service run first in _infer_project_type, so
        # this only decides the case "has a main(), no web signal at all".
        scanned = 0
        for f in files:
            if f.suffix != ".java":
                continue
            if scanned >= _MAX_SOURCE_FILES_SCANNED:
                break
            scanned += 1
            text = _read_text(f)
            if _JAVA_MAIN.search(text) and not _JAVA_SERVICE_BOOTSTRAP.search(text):
                return f
        return None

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
    http_service: bool,
    http_service_evidence: list[str],
) -> tuple[ProjectType, list[str]]:
    if framework in _HTTP_SERVICE_FRAMEWORKS:
        return ProjectType.WEB_API, [f"framework '{framework}' detected"]
    if framework in _FRONTEND_FRAMEWORKS:
        return ProjectType.WEB_APPLICATION, [f"framework '{framework}' detected"]

    if primary_language == "Python" and _contains_word(manifest_text, "celery"):
        return ProjectType.BACKGROUND_WORKER, ["dependency manifest references 'celery', no web framework detected"]

    # A real HTTP-listener / WSGI-ASGI-server / Procfile-web signal, even
    # without a recognised framework name — this is what used to leave a
    # legit stdlib-http.server or lesser-known-framework web app as
    # UNKNOWN -> INSUFFICIENT_EVIDENCE.
    if http_service:
        return ProjectType.WEB_API, http_service_evidence

    cli_entry = _has_cli_entry_point(files, primary_language)
    if cli_entry:
        rel = _rel(cli_entry, project_path)
        if primary_language == "Java":
            return ProjectType.CLI_APPLICATION, [
                f"{rel} has a `public static void main` entry point and no web framework or HTTP-server signal"
            ]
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
        if entry_point is None:
            # A CLI detected via a `__main__` + argparse/click block: use
            # that exact file so structure.entry_point has something
            # concrete to verify instead of NOT_ASSESSED.
            cli_file = _has_cli_entry_point(files, primary_language)
            if cli_file is not None:
                entry_point = _rel(cli_file, project_path)
                entry_ev = [f"{entry_point} has a __main__ block (CLI entry point)"]
        record("entry_point", entry_point, DetectionConfidence.HIGH if entry_ev else DetectionConfidence.LOW, entry_ev or ["no recognized entry point found"])

        test_framework, test_ev = _detect_test_framework(files, project_path, primary_language, manifest_path)
        record("test_framework", test_framework, DetectionConfidence.HIGH if test_ev else DetectionConfidence.LOW, test_ev or ["no test framework signature found"])

        build_system, build_ev = _detect_build_system(files, project_path, primary_language, manifest_path)
        record("build_system", build_system, DetectionConfidence.HIGH if build_ev else DetectionConfidence.LOW, build_ev or ["no build system signature found"])

        package_manager, pm_ev = _detect_package_manager(files, project_path)
        record("package_manager", package_manager, DetectionConfidence.HIGH if pm_ev else DetectionConfidence.LOW, pm_ev or ["no lockfile found"])

        procfile_command, procfile_ev = _detect_procfile_web_command(files, project_path)
        http_service, http_ev = _detect_http_service(
            files, project_path, primary_language, framework, manifest_text, manifest_path, procfile_command
        )

        project_type, type_ev = _infer_project_type(
            framework=framework,
            docker_detected=docker_detected,
            files=files,
            project_path=project_path,
            component_root=root,
            primary_language=primary_language,
            manifest_path=manifest_path,
            manifest_text=manifest_text,
            http_service=http_service,
            http_service_evidence=http_ev,
        )
        record("project_type", project_type.value, DetectionConfidence.HIGH if type_ev else DetectionConfidence.LOW, type_ev or ["no project-type signal matched"])

        start_command, start_ev = _detect_start_command(
            files,
            project_path,
            primary_language,
            framework,
            entry_point,
            manifest_path,
            package_manager,
            is_http_service=http_service or project_type in (ProjectType.WEB_API, ProjectType.CONTAINERIZED_SERVICE),
            procfile_command=procfile_command,
        )
        record(
            "start_command",
            start_command,
            DetectionConfidence.HIGH if procfile_ev else (DetectionConfidence.MEDIUM if start_ev else DetectionConfidence.LOW),
            (procfile_ev + start_ev) or ["no evidence-backed start command"],
        )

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
            start_command=start_command,
            evidence=evidence,
        )
        return component, evidence
