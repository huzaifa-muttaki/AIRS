"""
Shared source-file / line counting for every language's static analysis
— replaces the orchestrator's hard-coded `rglob("*.py")`.

"Lines analyzed" must be honest: it counts non-blank lines of the real
source files the analyzers were pointed at, never a guess, and never
vendored / generated code.
"""

from __future__ import annotations

from pathlib import Path

# Directories that never contain first-party source worth analyzing.
EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "bower_components",
        "vendor",
        "dist",
        "build",
        "out",
        ".next",
        ".nuxt",
        ".svelte-kit",
        ".turbo",
        ".cache",
        "coverage",
        ".nyc_output",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        "site-packages",
        "target",
        ".gradle",
        ".mvn",
        "bin",
        "obj",
    }
)

# Generated single-file artifacts that slip past the directory filter.
_GENERATED_SUFFIXES = (".min.js", ".min.css", ".bundle.js", ".map", ".d.ts")


def _is_excluded(path: Path, root: Path) -> bool:
    rel_parts = path.relative_to(root).parts
    if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
        return True
    name = path.name
    return any(name.endswith(sfx) for sfx in _GENERATED_SUFFIXES)


def iter_source_files(root: Path, extensions: set[str]) -> list[Path]:
    """Every file under `root` with one of `extensions` (lower-case, incl.
    the dot), excluding vendored / generated trees. Deterministic order."""
    exts = {e.lower() for e in extensions}
    out: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in exts:
            continue
        if _is_excluded(path, root):
            continue
        out.append(path)
    return out


def count_non_blank_lines(file_path: Path) -> int:
    try:
        text = file_path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError):
        return 0
    return sum(1 for line in text.splitlines() if line.strip())


def count_source(root: Path, extensions: set[str]) -> tuple[int, int]:
    """(files, non-blank lines) for the given extensions under `root`."""
    files = iter_source_files(root, extensions)
    return len(files), sum(count_non_blank_lines(f) for f in files)


# Per-language extension sets — the single source of truth for "what
# counts as source" in each language's static analysis.
PYTHON_EXTENSIONS = {".py"}
JS_EXTENSIONS = {".js", ".jsx", ".mjs", ".cjs"}
TS_EXTENSIONS = {".ts", ".tsx", ".mts", ".cts"}
JS_TS_EXTENSIONS = JS_EXTENSIONS | TS_EXTENSIONS
JAVA_EXTENSIONS = {".java"}
