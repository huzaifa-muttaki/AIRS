"""
AIExplanationProvider protocol — BACKEND_ARCHITECTURE.md §13. The pipeline
(app/worker/tasks.py) only ever depends on this interface and
`get_ai_explanation_provider()`, never on `anthropic` directly — swapping
providers later means writing one new class and changing the factory,
nothing else.

`ExplanationInput`/`ExplanationOutput` are plain dataclasses, not ORM
models, matching `app/analysis/static/base.py`'s `FindingData` — the
provider has no reason to import SQLAlchemy models, and staying ORM-free
keeps it unit-testable without a DB session.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class FindingSummary:
    """A normalized Finding, stripped to what's useful to explain — no
    file contents, no source code, just the tool's own conclusion."""

    id: str
    severity: str
    category: str
    title: str
    description: str
    effort: str
    source_tool: str | None = None
    rule_id: str | None = None
    file_path: str | None = None
    line_number: int | None = None


@dataclass
class ExplanationInput:
    signals: dict
    findings: list[FindingSummary]
    stage_summaries: dict


@dataclass
class ExplanationOutput:
    summary: str
    prioritized_findings: list[str]


class AIExplanationError(Exception):
    """The provider failed to produce an explanation — missing config,
    exhausted retries, an unrecoverable API error, or an empty response.
    Never raised for "the model's JSON wasn't perfectly formed"; see
    anthropic_provider.py's parsing fallback for that case."""


class AIExplanationTimeoutError(AIExplanationError):
    """The provider call specifically timed out — maps to
    AIExplanationStatus.TIMEOUT rather than the generic ERROR status."""


class AIExplanationProvider(Protocol):
    def explain(self, input: ExplanationInput) -> ExplanationOutput: ...


def get_ai_explanation_provider() -> AIExplanationProvider:
    """The one indirection point between the pipeline and Anthropic —
    imported lazily so nothing outside this function needs the
    `anthropic` package installed to import this module."""
    from app.analysis.ai.anthropic_provider import AnthropicExplanationProvider

    return AnthropicExplanationProvider()
