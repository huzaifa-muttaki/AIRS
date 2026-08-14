"""
ScoringProfile — BACKEND_ARCHITECTURE.md §12. Loads the versioned YAML
config that holds every scoring weight/threshold this phase uses, so
none of it is a hardcoded `if/else` scattered through Python. Every
`ValidationReport` records `ScoringProfile.version`, matching §12's
"a report's exact scoring logic is always reconstructable" requirement.

Cached like `app.core.config.get_settings()` — loaded once, reused for
the process lifetime. A malformed or missing file fails loudly here, at
load time, not silently later while scoring a real job.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.core.config import get_settings

settings = get_settings()


class ScoringProfileError(Exception):
    pass


@dataclass(frozen=True)
class ScoringProfile:
    version: str
    severity_penalty: dict[str, int]
    deployment_confidence_weights: dict[str, float]
    critical_findings_cap: int
    runtime_stability_floor_threshold: int
    runtime_stability_floor_cap: int
    validation_status_thresholds: dict[str, int]
    human_attention_required_severities: set[str]
    human_attention_required_efforts: set[str]
    runtime_crash_cap: int
    technical_debt_density_penalty_multiplier: float
    technical_debt_density_penalty_cap: float
    # Minimum share (0.0-1.0) of the deployment_confidence weight that
    # must come from genuinely-measured signals before any numeric score
    # or verdict beyond "Insufficient Evidence" is allowed. v1 has no
    # such field (older reports predate this gate) — defaults to 0.0
    # (no gate) so a v1 profile still parses if ever loaded again.
    minimum_coverage_ratio: float = 0.0


def _parse(raw: dict) -> ScoringProfile:
    try:
        return ScoringProfile(
            version=raw["version"],
            severity_penalty=dict(raw["severity_penalty"]),
            deployment_confidence_weights=dict(raw["deployment_confidence_weights"]),
            critical_findings_cap=raw["hard_gates"]["critical_findings_cap"],
            runtime_stability_floor_threshold=raw["hard_gates"]["runtime_stability_floor_threshold"],
            runtime_stability_floor_cap=raw["hard_gates"]["runtime_stability_floor_cap"],
            validation_status_thresholds=dict(raw["validation_status_thresholds"]),
            human_attention_required_severities=set(raw["human_attention_required"]["severities"]),
            human_attention_required_efforts=set(raw["human_attention_required"]["efforts"]),
            runtime_crash_cap=raw["runtime_crash_cap"],
            technical_debt_density_penalty_multiplier=raw["technical_debt_density_penalty_multiplier"],
            technical_debt_density_penalty_cap=raw["technical_debt_density_penalty_cap"],
            minimum_coverage_ratio=raw.get("minimum_coverage_ratio", 0.0),
        )
    except KeyError as exc:
        raise ScoringProfileError(f"scoring profile is missing required key: {exc}") from exc


@lru_cache
def load_scoring_profile() -> ScoringProfile:
    path = Path(settings.scoring_profile_path)
    if not path.is_absolute():
        # settings.scoring_profile_path is relative to the BACKEND/ dir
        # (matches how the app is always run — uvicorn/celery both start
        # with cwd=BACKEND/), not to this file's own location.
        path = Path.cwd() / path
    if not path.is_file():
        raise ScoringProfileError(f"scoring profile not found at {path}")

    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise ScoringProfileError(f"scoring profile at {path} is not valid YAML: {exc}") from exc

    if not isinstance(raw, dict):
        raise ScoringProfileError(f"scoring profile at {path} did not parse to a mapping")

    return _parse(raw)
