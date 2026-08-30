"""
OSV.dev batch scanner — BACKEND_ARCHITECTURE.md §9.

AIRS queries OSV.dev's free, keyless batch API rather than running
`npm audit` / OWASP Dependency-Check: OSV covers PyPI, npm and Maven from
one endpoint AIRS already uses, needs no auth, and — crucially — never
executes any project code (it's a lookup over name==version pairs AIRS
parsed from lockfiles). `npm audit` would run npm (and its lifecycle
scripts) and only works for npm-style lockfiles; OWASP-DC downloads the
whole NVD database. OSV is the pragmatic, honest choice for all four
supported stacks.

Never raises: a network failure / non-200 becomes an `unavailable`
result the caller reports as INSUFFICIENT_EVIDENCE, never a PASS and
never a crashed stage.
"""

from __future__ import annotations

import re
import time

import httpx

from app.analysis.dependencies.base import DependencyEcosystem, Package, Vulnerability
from app.core.config import get_settings

settings = get_settings()

_BATCH_URL = "https://api.osv.dev/v1/querybatch"
_VULN_URL = "https://api.osv.dev/v1/vulns/"
_BATCH_SIZE = 900  # OSV caps a batch at 1000 queries


class OsvScanResult:
    def __init__(self, status: str, vulnerabilities: list[Vulnerability], detail: str = ""):
        self.status = status  # "ok" | "unavailable"
        self.vulnerabilities = vulnerabilities
        self.detail = detail


def scan_packages(packages: list[Package]) -> OsvScanResult:
    if not packages:
        return OsvScanResult("ok", [], "no packages to query")

    queries = [
        {"package": {"name": p.name, "ecosystem": p.ecosystem.value}, "version": p.version} for p in packages
    ]
    hits: list[tuple[Package, list[dict]]] = []
    try:
        with httpx.Client(timeout=settings.osv_request_timeout_seconds) as client:
            for start in range(0, len(queries), _BATCH_SIZE):
                chunk = queries[start : start + _BATCH_SIZE]
                results = _post_batch(client, chunk)
                for pkg, res in zip(packages[start : start + _BATCH_SIZE], results):
                    vulns = res.get("vulns") or []
                    if vulns:
                        hits.append((pkg, vulns))
            # The batch endpoint returns only ids; hydrate the details.
            detail_cache: dict[str, dict] = {}
            normalized: list[Vulnerability] = []
            for pkg, vulns in hits:
                for stub in vulns:
                    vid = stub.get("id", "")
                    full = detail_cache.get(vid)
                    if full is None:
                        full = _get_vuln(client, vid)
                        detail_cache[vid] = full or {}
                    normalized.append(_normalize(pkg, vid, full or stub))
    except httpx.HTTPError as exc:
        return OsvScanResult(
            "unavailable",
            [],
            f"the OSV.dev vulnerability database could not be reached ({type(exc).__name__}).",
        )
    return OsvScanResult("ok", normalized, f"queried {len(packages)} package(s) against OSV.dev")


def _post_batch(client: httpx.Client, chunk: list[dict]) -> list[dict]:
    last: httpx.HTTPError | None = None
    for attempt in range(3):
        try:
            r = client.post(_BATCH_URL, json={"queries": chunk})
            r.raise_for_status()
            return r.json().get("results", [{}] * len(chunk))
        except httpx.HTTPError as exc:
            last = exc
            time.sleep(settings.osv_retry_backoff_seconds * (2**attempt))
    raise last  # type: ignore[misc]


def _get_vuln(client: httpx.Client, vid: str) -> dict | None:
    try:
        r = client.get(f"{_VULN_URL}{vid}")
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError:
        return None  # detail lookup is best-effort; the id + package is still real evidence


_CVSS_SCORE = re.compile(r"CVSS:3\.[01]/[A-Z:/]+")


def _normalize(pkg: Package, vid: str, data: dict) -> Vulnerability:
    aliases = [a for a in (data.get("aliases") or []) if a != vid]
    summary = (data.get("summary") or (data.get("details") or "")[:300] or "Known vulnerability").strip()

    raw_sev = None
    score = None
    for s in data.get("severity") or []:
        if s.get("type", "").startswith("CVSS") and s.get("score"):
            raw_sev = s["score"]
            score = _cvss_base_score(s["score"])
            break
    ghsa_sev = ((data.get("database_specific") or {}).get("severity") or "").upper()
    if raw_sev is None and ghsa_sev:
        raw_sev = ghsa_sev

    normalized = _to_severity(score, ghsa_sev)

    ref = None
    for r in data.get("references") or []:
        if r.get("type") in ("ADVISORY", "WEB") and r.get("url"):
            ref = r["url"]
            if r["type"] == "ADVISORY":
                break
    if ref is None:
        ref = f"https://osv.dev/vulnerability/{vid}"

    return Vulnerability(
        package=pkg.name,
        version=pkg.version,
        ecosystem=pkg.ecosystem,
        advisory_id=vid,
        aliases=aliases,
        severity=normalized,
        raw_severity=raw_sev,
        summary=summary,
        reference_url=ref,
    )


def _cvss_base_score(vector: str) -> float | None:
    """OSV gives the CVSS vector string, not the score. Rather than pull
    in a CVSS library, map the vector's own Base metrics — good enough for
    a severity bucket, and the exact vector is preserved verbatim in
    `raw_severity` for anyone who wants the precise number."""
    try:
        parts = dict(kv.split(":", 1) for kv in vector.split("/") if ":" in kv)
    except ValueError:
        return None
    weights = {
        "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
        "AC": {"L": 0.77, "H": 0.44},
        "PR": {"N": 0.85, "L": 0.62, "H": 0.27},
        "UI": {"N": 0.85, "R": 0.62},
        "C": {"H": 0.56, "L": 0.22, "N": 0.0},
        "I": {"H": 0.56, "L": 0.22, "N": 0.0},
        "A": {"H": 0.56, "L": 0.22, "N": 0.0},
    }
    try:
        iss = 1 - (1 - weights["C"][parts["C"]]) * (1 - weights["I"][parts["I"]]) * (1 - weights["A"][parts["A"]])
        if iss <= 0:
            return 0.0
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
        exploit = 8.22 * weights["AV"][parts["AV"]] * weights["AC"][parts["AC"]] * weights["PR"][parts["PR"]] * weights["UI"][parts["UI"]]
        scope_changed = parts.get("S") == "C"
        if scope_changed:
            base = min(1.08 * (impact + exploit), 10)
        else:
            base = min(impact + exploit, 10)
        import math

        return math.ceil(base * 10) / 10
    except (KeyError, ValueError):
        return None


def _to_severity(cvss_score: float | None, ghsa: str) -> str:
    if cvss_score is not None:
        if cvss_score >= 9.0:
            return "critical"
        if cvss_score >= 7.0:
            return "high"
        if cvss_score >= 4.0:
            return "medium"
        return "low"
    return {
        "CRITICAL": "critical",
        "HIGH": "high",
        "MODERATE": "medium",
        "MEDIUM": "medium",
        "LOW": "low",
    }.get(ghsa, "medium")  # unknown -> medium (not high): don't over-alarm on a missing score


# Re-export for the aggregator / tests.
__all__ = ["scan_packages", "OsvScanResult", "DependencyEcosystem"]
