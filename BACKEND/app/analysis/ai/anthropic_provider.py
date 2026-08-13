"""
AnthropicExplanationProvider — the only file in this codebase that
imports `anthropic`. Builds a versioned prompt from ExplanationInput,
calls the Messages API with its own timeout (independent of the rest of
the pipeline, per BACKEND_ARCHITECTURE.md §13), and parses the response
into ExplanationOutput.

Retries are the SDK's own built-in retry behavior (`max_retries=2`, its
default — 3 attempts total with backoff), not a hand-rolled loop: the
SDK already retries exactly the transient cases worth retrying (408,
409, 429, 5xx) and never retries auth/bad-request errors, which is the
same policy this provider would otherwise have to reimplement.
"""

import json

import anthropic

from app.analysis.ai.explanation_provider import (
    AIExplanationError,
    AIExplanationTimeoutError,
    ExplanationInput,
    ExplanationOutput,
)
from app.core.config import get_settings

settings = get_settings()


def _build_prompt(explanation_input: ExplanationInput) -> str:
    findings_lines = (
        "\n".join(
            f"- [{f.severity}/{f.category}] {f.title}: {f.description} (estimated effort: {f.effort})"
            for f in explanation_input.findings
        )
        or "(no findings)"
    )
    return (
        "You are helping a developer understand an automated production-readiness "
        "validation report for their software project. The signals, scores, and "
        "findings below were already computed by a deterministic engine — do not "
        "invent, recalculate, second-guess, or contradict them. Your job is only to "
        "explain the result in plain language: the strongest positives, the most "
        "important weaknesses, why the overall status was reached, and what to "
        "prioritize fixing first.\n\n"
        f"Engineering signals:\n{json.dumps(explanation_input.signals, indent=2)}\n\n"
        f"Findings:\n{findings_lines}\n\n"
        f"Stage summaries:\n{json.dumps(explanation_input.stage_summaries, indent=2)}\n\n"
        "Respond with only a single JSON object, no other text, with exactly two fields:\n"
        '  "summary": a concise explanation (3-6 sentences) of the result above\n'
        '  "prioritized_findings": finding titles from above, ordered by importance '
        "to fix first (empty list if there are no findings)"
    )


def _parse_response(text: str) -> ExplanationOutput:
    """Best-effort JSON parse of the model's response. Falls back to
    treating the whole response as the summary rather than raising — an
    imperfectly-formatted-but-real explanation is more useful than an
    error, and the JSON contract is a prompt instruction to the model,
    not a protocol it's guaranteed to follow."""
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "summary" in data:
            prioritized = data.get("prioritized_findings") or []
            if isinstance(prioritized, list):
                return ExplanationOutput(summary=str(data["summary"]), prioritized_findings=[str(p) for p in prioritized])
    except (json.JSONDecodeError, TypeError):
        pass
    return ExplanationOutput(summary=text, prioritized_findings=[])


class AnthropicExplanationProvider:
    def explain(self, explanation_input: ExplanationInput) -> ExplanationOutput:
        if not settings.anthropic_api_key:
            raise AIExplanationError("ANTHROPIC_API_KEY is not configured.")

        client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key, timeout=settings.ai_explanation_timeout_seconds
        )
        prompt = _build_prompt(explanation_input)

        try:
            response = client.messages.create(
                model=settings.anthropic_model,
                max_tokens=settings.ai_explanation_max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APITimeoutError as exc:
            raise AIExplanationTimeoutError("Anthropic API call timed out.") from exc
        except anthropic.AnthropicError as exc:
            raise AIExplanationError(f"Anthropic API call failed: {type(exc).__name__}") from exc

        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text").strip()
        if not text:
            raise AIExplanationError("Anthropic returned an empty response.")

        return _parse_response(text)
