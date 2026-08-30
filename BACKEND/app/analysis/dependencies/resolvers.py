"""
Java dependency resolution inside the AIRS sandbox.

A pom.xml / build.gradle only lists *direct* dependencies, and Spring
Boot / BOM-managed versions aren't even in the file. The honest complete
answer is the *resolved* graph, which only the project's own build tool
can produce. We ask it — `mvn dependency:list` / `./gradlew dependencies`
— inside the same disposable, non-root, secret-free CommandWorkspace the
build/static checks already use. Never modifies the project.

Returns (packages, outcome, detail). `outcome` is a
DependencyAnalysisOutcome value string.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path

from app.analysis.dependencies.base import DependencyAnalysisOutcome, DependencyEcosystem, Package
from app.core.config import get_settings

settings = get_settings()

# `mvn dependency:list` outputFile lines. maven-dependency-plugin >= 3.7
# appends " -- module <name> [auto]" after the scope, so we must not
# anchor hard on end-of-line. re.M: the file holds one dependency per
# line.  e.g. "   org.yaml:snakeyaml:jar:1.30:compile -- module ..."
_MVN_LINE = re.compile(
    r"^\s*([\w.\-]+):([\w.\-]+):(?:jar|war|pom|ear):([\w.\-+]+)(?::([\w.\-]+))?(?:\s+--\s+module\b.*)?\s*$",
    re.M,
)
# `gradle dependencies` tree lines. Gradle prints the *requested* version
# then " -> <resolved>" when a conflict was resolved — we want the
# resolved one.  e.g. "\--- com.google.guava:guava:32.0.0-jre -> 33.0.0-jre (*)"
_GRADLE_LINE = re.compile(r"[\\+|`\s-]+([\w.\-]+):([\w.\-]+):(?:[\w.\-+]+\s*->\s*)?([\w.\-+]+)", re.M)


@contextmanager
def _default_java_workspace(component_path: Path):
    from app.analysis.sandbox.command_runner import CommandWorkspace, image_for_language

    with CommandWorkspace(image_for_language("Java"), component_path) as ws:
        yield ws


def resolve_java(component_path: Path, build_tool: str, *, workspace_factory=_default_java_workspace):
    if build_tool == "gradle" and not (component_path / "gradlew").is_file():
        return [], DependencyAnalysisOutcome.UNAVAILABLE.value, (
            "no Gradle wrapper (./gradlew) — AIRS resolves the dependency graph through the project's own "
            "build tool and does not assume a system Gradle."
        )

    if build_tool == "maven":
        cmd = ["mvn", "-B", "-ntp", "dependency:list", "-DincludeScope=runtime", "-DoutputFile=/tmp/airs-deps.txt", "-DappendOutput=true"]
        read = ["sh", "-c", "cat /tmp/airs-deps.txt 2>/dev/null || true"]
        line_re = _MVN_LINE
    else:
        cmd = ["./gradlew", "-q", "--no-daemon", "--console=plain", "dependencies", "--configuration", "runtimeClasspath"]
        read = None
        line_re = _GRADLE_LINE

    try:
        with workspace_factory(component_path) as ws:
            run = ws.run(cmd, timeout_seconds=settings.deployment_validation_build_timeout_seconds)
            if run.timed_out:
                return [], DependencyAnalysisOutcome.UNAVAILABLE.value, f"{build_tool} dependency resolution timed out"
            text = run.stdout or ""
            if read is not None:
                cat = ws.run(read)
                text = (cat.stdout or "") or text
            if run.exit_code not in (0, None) and not _has_dep_lines(text, line_re):
                return [], DependencyAnalysisOutcome.UNAVAILABLE.value, (
                    f"{build_tool} could not resolve the dependency graph (exit {run.exit_code})."
                )
    except Exception as exc:  # noqa: BLE001 — a sandbox failure is UNAVAILABLE, never a pass
        return [], DependencyAnalysisOutcome.UNAVAILABLE.value, f"the analysis sandbox could not resolve dependencies: {exc}"

    packages: dict[tuple[str, str], Package] = {}
    for m in line_re.finditer(text):
        g, a, v = m.group(1), m.group(2), m.group(3)
        scope = m.group(4) if line_re is _MVN_LINE else None
        if scope in ("test", "provided"):
            continue
        if v in ("", "->"):
            continue
        packages[(f"{g}:{a}", v)] = Package(f"{g}:{a}", v, DependencyEcosystem.MAVEN, direct=False, source_file=None)

    if not packages:
        return [], DependencyAnalysisOutcome.NO_DEPENDENCIES.value, f"{build_tool} resolved no runtime dependencies"
    return list(packages.values()), DependencyAnalysisOutcome.ANALYZED.value, f"{build_tool} resolved {len(packages)} dependency(ies)"


def _has_dep_lines(text: str, line_re: re.Pattern) -> bool:
    return line_re.search(text) is not None
