"""
M3-F — environment-variable evidence.

Cross-references the *names* declared in a project's `.env.example`
(or .env.sample / .env.template) against the environment-variable
*references* actually present in its source, for all four supported
languages. Produces named-but-value-free evidence:

  DOCUMENTED   — declared in .env.example AND referenced in source
  DECLARED     — declared in .env.example, no source reference found
                 (may be consumed by a framework/library indirectly)
  REFERENCED   — referenced in source, NOT declared in .env.example
                 (a config surface the project does not document)

AIRS never reads, stores, or reports a variable's *value*. Only the
left-hand side of each `.env` line is parsed; everything after the
first `=` is discarded immediately.

This is advisory evidence. It never becomes "MISSING at runtime" here —
only an actual build/startup failure can prove a variable is required,
and that shows up as its own check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_ENV_EXAMPLE_NAMES = (".env.example", ".env.sample", ".env.template", ".env.dist", "env.example")

# left-hand side of a dotenv line:  FOO=... / export FOO=... / FOO =
_DOTENV_KEY = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")

_SOURCE_REF_PATTERNS = (
    # Python
    re.compile(r"""os\.environ(?:\.get)?\(\s*['"]([A-Z_][A-Z0-9_]*)['"]"""),
    re.compile(r"""os\.environ\[\s*['"]([A-Z_][A-Z0-9_]*)['"]\s*\]"""),
    re.compile(r"""os\.getenv\(\s*['"]([A-Z_][A-Z0-9_]*)['"]"""),
    # JS / TS
    re.compile(r"""process\.env\.([A-Z_][A-Z0-9_]*)"""),
    re.compile(r"""process\.env\[\s*['"]([A-Z_][A-Z0-9_]*)['"]\s*\]"""),
    re.compile(r"""import\.meta\.env\.([A-Z_][A-Z0-9_]*)"""),
    # Java
    re.compile(r"""System\.getenv\(\s*"([A-Z_][A-Z0-9_]*)"\s*\)"""),
    re.compile(r"""@Value\(\s*"\$\{([A-Za-z_][\w.]*)"""),
)

_SOURCE_EXTS = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java"}
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "target", ".next"}

# common framework-provided names that being undocumented is not notable
_FRAMEWORK_PROVIDED = {"NODE_ENV", "PORT", "HOME", "PATH", "PWD", "CI", "TZ", "LANG"}


@dataclass
class EnvEvidence:
    documented: list[str] = field(default_factory=list)
    declared_only: list[str] = field(default_factory=list)
    referenced_undocumented: list[str] = field(default_factory=list)
    example_file: str | None = None
    example_present: bool = False

    @property
    def counts(self) -> dict:
        return {
            "documented": len(self.documented),
            "declaredOnly": len(self.declared_only),
            "referencedUndocumented": len(self.referenced_undocumented),
        }


def _parse_env_example_names(path: Path) -> list[str]:
    names: list[str] = []
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = _DOTENV_KEY.match(line)
            if m:
                names.append(m.group(1))  # NAME only — value is never read
    except OSError:
        return []
    return names


def _scan_source_refs(project_path: Path) -> set[str]:
    found: set[str] = set()
    for path in project_path.rglob("*"):
        if not path.is_file() or path.suffix not in _SOURCE_EXTS:
            continue
        if any(part in _SKIP_DIRS for part in path.relative_to(project_path).parts[:-1]):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for rx in _SOURCE_REF_PATTERNS:
            for m in rx.finditer(text):
                found.add(m.group(1))
    return found


def analyze_environment(project_path: Path) -> EnvEvidence:
    example_path = None
    for name in _ENV_EXAMPLE_NAMES:
        candidate = project_path / name
        if candidate.is_file():
            example_path = candidate
            break
    # also accept a component-nested example (frontend/.env.example)
    if example_path is None:
        for name in _ENV_EXAMPLE_NAMES:
            hits = [p for p in project_path.rglob(name) if p.is_file() and not any(
                part in _SKIP_DIRS for part in p.relative_to(project_path).parts[:-1]
            )]
            if hits:
                example_path = hits[0]
                break

    declared = set(_parse_env_example_names(example_path)) if example_path else set()
    referenced = _scan_source_refs(project_path)

    documented = sorted(declared & referenced)
    declared_only = sorted(declared - referenced)
    referenced_undocumented = sorted(n for n in (referenced - declared) if n not in _FRAMEWORK_PROVIDED)

    return EnvEvidence(
        documented=documented,
        declared_only=declared_only,
        referenced_undocumented=referenced_undocumented,
        example_file=example_path.relative_to(project_path).as_posix() if example_path else None,
        example_present=example_path is not None,
    )
