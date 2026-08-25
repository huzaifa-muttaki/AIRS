"""
A2 — STATIC_ASSETS: for a static HTML/CSS/JS component (no backend
manifest, no execution model of its own — see StaticWebAdapter), the
one thing AIRS can meaningfully and safely check without running
anything is whether the local assets an HTML page references
(<link href>, <script src>, <img src>) actually exist on disk. Pure
static analysis — parses text, never executes anything, so it needs no
sandbox at all. Deliberately narrow: no HTML/CSS spec validation, no
JS linting, no external-URL reachability checks (that would mean
AIRS-initiated outbound network calls to arbitrary third-party hosts
named in an uploaded file — a real SSRF-shaped risk this check avoids
entirely by only ever resolving local, relative filesystem paths).
"""

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from app.analysis.deployment.contracts import CheckResult, PlannedCheck, build_result, not_applicable_result
from app.models.enums import CheckStatus

_ASSET_REF_RE = re.compile(
    r"""<(?:link|script|img)\b[^>]*?\b(?:href|src)\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)


def _is_local_reference(ref: str) -> bool:
    if ref.startswith("data:") or ref.startswith("#"):
        return False
    parsed = urlparse(ref)
    if parsed.scheme or parsed.netloc:
        return False  # http(s)://, //cdn.example.com, mailto:, etc. — not a local file
    return True


def run(plan: PlannedCheck, project_path: Path, component_files: list[Path]) -> CheckResult:
    if not plan.applicable:
        return not_applicable_result(plan, plan.reason)

    started = datetime.now(timezone.utc)
    html_files = [f for f in component_files if f.suffix.lower() in (".html", ".htm")]

    broken: list[str] = []
    checked = 0
    for html_file in html_files:
        try:
            text = html_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in _ASSET_REF_RE.finditer(text):
            ref = match.group(1).split("?")[0].split("#")[0]
            if not ref or not _is_local_reference(ref):
                continue
            checked += 1
            resolved = (html_file.parent / ref) if not ref.startswith("/") else (project_path / ref.lstrip("/"))
            if not resolved.exists():
                rel_html = html_file.relative_to(project_path).as_posix()
                broken.append(f"{rel_html} references missing local asset '{ref}'")

    status_pass = len(broken) == 0
    return build_result(
        plan,
        status=CheckStatus.PASS if status_pass else CheckStatus.FAIL,
        summary=(
            f"All {checked} local asset reference(s) across {len(html_files)} HTML file(s) resolve."
            if status_pass
            else f"{len(broken)} of {checked} local asset reference(s) do not resolve to a real file."
        ),
        evidence={"htmlFilesScanned": len(html_files), "assetReferencesChecked": checked, "brokenReferences": broken[:20]},
        started_at=started,
    )
