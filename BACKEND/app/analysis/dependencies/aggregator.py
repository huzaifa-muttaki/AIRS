"""
DependencyAggregator — BACKEND_ARCHITECTURE.md §9, Milestone 2.

Per component, per ecosystem: detect a manifest, prefer a fully-resolved
lockfile (or, for Java, the build tool's resolved graph), scan the
resolved name==version pairs against OSV.dev, and record one honest
`EcosystemResult`. "Scanner ran, 0 vulnerabilities" and "scanner did not
run" are different outcomes and never both read as PASS.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.analysis.dependencies.base import (
    DependencyAnalysisOutcome,
    DependencyEcosystem,
    DependencyRunResult,
    EcosystemResult,
    Package,
)
from app.analysis.dependencies import parsers
from app.analysis.dependencies.osv import scan_packages
from app.analysis.dependencies.resolvers import resolve_java

# lockfile -> parser, in preference order per ecosystem
_PY_LOCKFILES = [("poetry.lock", parsers.parse_poetry_lock), ("Pipfile.lock", parsers.parse_pipfile_lock)]
_PY_MANIFESTS = [("requirements.txt", parsers.parse_requirements_txt), ("pyproject.toml", parsers.parse_pyproject_toml)]
_JS_LOCKFILES = [
    ("package-lock.json", parsers.parse_package_lock_json),
    ("npm-shrinkwrap.json", parsers.parse_package_lock_json),
    ("yarn.lock", parsers.parse_yarn_lock),
    ("pnpm-lock.yaml", parsers.parse_pnpm_lock_yaml),
]


@dataclass
class _Detected:
    ecosystem: DependencyEcosystem
    source_file: str
    parser_output: tuple[list[Package], str | None]
    lockfile: bool


class DependencyAggregator:
    def __init__(self, *, java_resolver=resolve_java, osv=scan_packages):
        self._resolve_java = java_resolver
        self._osv = osv

    def scan(self, project_path: Path, profile=None) -> DependencyRunResult:
        result = DependencyRunResult()
        components = list(getattr(profile, "components", None) or [])
        if not components:
            # No profile — legacy path: treat the whole tree as one anonymous component.
            components = [_AnonComponent(project_path)]

        for comp in components:
            root = project_path / (getattr(comp, "root_path", "") or "")
            lang = getattr(comp, "primary_language", None)
            eco = self._ecosystem_for(lang)
            if eco is None:
                continue  # unsupported ecosystem for dependency security in this milestone

            if eco is DependencyEcosystem.MAVEN:
                result.ecosystems.append(self._scan_java(comp, root, project_path))
            else:
                result.ecosystems.append(self._scan_host(comp, root, project_path, eco))

        if not result.ecosystems:
            result.ecosystems.append(
                EcosystemResult(
                    ecosystem=DependencyEcosystem.PYPI,
                    outcome=DependencyAnalysisOutcome.NOT_DETECTED,
                    source_file=None,
                    lockfile_used=False,
                    package_count=0,
                    scanner="osv.dev",
                    detail="No dependency manifest for a supported ecosystem (Python / npm / Maven) was found.",
                )
            )
        return result

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _ecosystem_for(language: str | None) -> DependencyEcosystem | None:
        if language == "Python":
            return DependencyEcosystem.PYPI
        if language in ("JavaScript", "TypeScript"):
            return DependencyEcosystem.NPM
        if language == "Java":
            return DependencyEcosystem.MAVEN
        return None

    def _detect_host(self, root: Path, project_path: Path, eco: DependencyEcosystem) -> _Detected | None:
        table = (
            (_PY_LOCKFILES, _PY_MANIFESTS)
            if eco is DependencyEcosystem.PYPI
            else (_JS_LOCKFILES, [("package.json", parsers.parse_package_json)])
        )
        lockfiles, manifests = table
        for name, fn in lockfiles:
            p = root / name
            if p.is_file():
                return _Detected(eco, self._rel(p, project_path), fn(self._read(p), self._rel(p, project_path)), True)
        for name, fn in manifests:
            p = root / name
            if p.is_file():
                return _Detected(eco, self._rel(p, project_path), fn(self._read(p), self._rel(p, project_path)), False)
        return None

    def _scan_host(self, comp, root: Path, project_path: Path, eco: DependencyEcosystem) -> EcosystemResult:
        det = self._detect_host(root, project_path, eco)
        base = _partial(comp, eco, "osv.dev")
        if det is None:
            return EcosystemResult(
                **base,
                outcome=DependencyAnalysisOutcome.NOT_DETECTED,
                source_file=None,
                lockfile_used=False,
                package_count=0,
                detail=f"No {eco.value} dependency manifest was found for this component.",
            )
        packages, parse_error = det.parser_output
        if parse_error:
            return EcosystemResult(
                **base,
                outcome=DependencyAnalysisOutcome.ERROR,
                source_file=det.source_file,
                lockfile_used=det.lockfile,
                package_count=0,
                detail=parse_error,
            )
        if not packages:
            if det.lockfile:
                outcome, detail = DependencyAnalysisOutcome.NO_DEPENDENCIES, f"{det.source_file} resolves to zero dependencies."
            else:
                outcome, detail = (
                    DependencyAnalysisOutcome.INSUFFICIENT_EVIDENCE,
                    f"{det.source_file} declares dependencies but only with version ranges — AIRS needs a lockfile "
                    f"to resolve concrete versions to scan.",
                )
            return EcosystemResult(**base, outcome=outcome, source_file=det.source_file, lockfile_used=det.lockfile, package_count=0, detail=detail)

        return self._run_osv(base, det.source_file, det.lockfile, packages)

    def _scan_java(self, comp, root: Path, project_path: Path) -> EcosystemResult:
        base = _partial(comp, DependencyEcosystem.MAVEN, "osv.dev")
        build_system = getattr(comp, "build_system", None)
        pom = root / "pom.xml"
        gradle = (root / "build.gradle").is_file() or (root / "build.gradle.kts").is_file()
        if build_system not in ("maven", "gradle") and not pom.is_file() and not gradle:
            return EcosystemResult(
                **base, outcome=DependencyAnalysisOutcome.NOT_DETECTED, source_file=None, lockfile_used=False,
                package_count=0, detail="No Maven (pom.xml) or Gradle (build.gradle) build file was found.",
            )
        source_file = self._rel(pom, project_path) if pom.is_file() else (
            self._rel(root / "build.gradle", project_path) if (root / "build.gradle").is_file()
            else self._rel(root / "build.gradle.kts", project_path)
        )
        tool = "maven" if (build_system == "maven" or pom.is_file()) else "gradle"
        packages, outcome_str, detail = self._resolve_java(root, tool)
        outcome = DependencyAnalysisOutcome(outcome_str)
        if outcome in (DependencyAnalysisOutcome.UNAVAILABLE, DependencyAnalysisOutcome.NO_DEPENDENCIES):
            return EcosystemResult(**base, outcome=outcome, source_file=source_file, lockfile_used=True, package_count=len(packages), detail=detail)
        return self._run_osv(base, source_file, True, packages, extra_detail=detail)

    def _run_osv(self, base: dict, source_file: str, lockfile: bool, packages: list[Package], extra_detail: str = "") -> EcosystemResult:
        scan = self._osv(packages)
        if scan.status != "ok":
            return EcosystemResult(
                **base, outcome=DependencyAnalysisOutcome.UNAVAILABLE, source_file=source_file,
                lockfile_used=lockfile, package_count=len(packages), detail=scan.detail,
            )
        detail = f"{len(packages)} dependency(ies) scanned against OSV.dev · {len(scan.vulnerabilities)} advisory match(es)."
        return EcosystemResult(
            **base, outcome=DependencyAnalysisOutcome.ANALYZED, source_file=source_file, lockfile_used=lockfile,
            package_count=len(packages), vulnerabilities=scan.vulnerabilities,
            detail=(f"{extra_detail} · {detail}" if extra_detail else detail),
        )

    @staticmethod
    def _read(p: Path) -> str:
        try:
            return p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    @staticmethod
    def _rel(p: Path, project_path: Path) -> str:
        try:
            return p.relative_to(project_path).as_posix()
        except ValueError:
            return p.name


def _partial(comp, eco: DependencyEcosystem, scanner: str) -> dict:
    return {
        "ecosystem": eco,
        "scanner": scanner,
        "component_id": getattr(comp, "id", None),
        "component_role": getattr(getattr(comp, "role", None), "value", None),
        "component_language": getattr(comp, "primary_language", None),
    }


class _AnonComponent:
    id = None
    role = None
    root_path = ""
    build_system = None

    def __init__(self, project_path: Path):
        # infer a single language from what's present (legacy no-profile path)
        self.primary_language = None
        if (project_path / "requirements.txt").is_file() or (project_path / "pyproject.toml").is_file():
            self.primary_language = "Python"
        elif (project_path / "package.json").is_file():
            self.primary_language = "JavaScript"
        elif (project_path / "pom.xml").is_file() or (project_path / "build.gradle").is_file():
            self.primary_language = "Java"
        self.dependency_manifest = None
