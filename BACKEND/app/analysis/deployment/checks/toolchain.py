"""
M3-C — Java runtime/toolchain evidence.

Advisory, per-Java-component check `build.runtime_toolchain`. It reports
what Java version the project declares it targets, what version AIRS's
sandbox provides, and whether they are compatible — never silently
downgrading, never modifying the project, never guessing a version the
project didn't state.

Advisory: a genuine version shortfall shows up as a real `build.build`
FAIL on its own (the compiler rejects it). This check exists to *explain*
that, and to surface a specified-but-satisfied or unspecified version as
plain evidence — so it must not itself move the verdict.
"""

from datetime import datetime, timezone
from pathlib import Path

from app.analysis.deployment.contracts import (
    CheckResult,
    PlannedCheck,
    build_result,
    component_root_path,
    not_applicable_result,
)
from app.analysis.deployment.java_version import (
    detect_declared_java_version,
    sandbox_java_major,
)
from app.core.config import get_settings
from app.models.enums import CheckStatus
from app.models.project_component import ProjectComponent

settings = get_settings()


def run(plan: PlannedCheck, component: ProjectComponent, project_path: Path) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    started = datetime.now(timezone.utc)
    component_path = component_root_path(component, project_path)
    declared = detect_declared_java_version(component_path)
    sandbox_major = sandbox_java_major(settings.deployment_validation_java_image)

    evidence = {
        "declaredVersion": declared.raw if declared else None,
        "declaredMajor": declared.major if declared else None,
        "declaredFrom": declared.source if declared else None,
        "sandboxImage": settings.deployment_validation_java_image,
        "sandboxMajor": sandbox_major,
    }

    if declared is None:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary=(
                "Java version not explicitly specified — the build files declare no compiler "
                f"source/target/release or toolchain version. AIRS's sandbox provides Java {sandbox_major or 'unknown'}."
            ),
            evidence={**evidence, "subStatus": "not_specified"},
            started_at=started,
        )

    if sandbox_major is None:
        return build_result(
            plan,
            status=CheckStatus.NOT_ASSESSED,
            summary=(
                f"Project targets Java {declared.major or declared.raw} ({declared.source}), but AIRS could not "
                "determine the sandbox's Java version from its image tag — compatibility not assessed."
            ),
            evidence={**evidence, "subStatus": "sandbox_unknown"},
            started_at=started,
        )

    if declared.major is not None and declared.major > sandbox_major:
        return build_result(
            plan,
            status=CheckStatus.FAIL,
            summary=(
                f"Required Java version is unavailable: the project targets Java {declared.major} "
                f"({declared.source}) but AIRS's sandbox provides Java {sandbox_major}. Any build/compile "
                "evidence below reflects that shortfall — AIRS does not downgrade the project's configuration."
            ),
            evidence={**evidence, "subStatus": "version_unavailable"},
            started_at=started,
        )

    return build_result(
        plan,
        status=CheckStatus.PASS,
        summary=(
            f"Project targets Java {declared.major or declared.raw} ({declared.source}); AIRS's sandbox "
            f"provides Java {sandbox_major} — compatible."
        ),
        evidence=evidence,
        started_at=started,
    )
