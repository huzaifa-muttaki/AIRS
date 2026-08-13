"""
The Anthropic API is fully mocked here — this suite never makes a real
network call. `anthropic.Anthropic` itself is replaced with a fake
client whose `.messages.create` is a plain callable under test control,
matching the boundary-mocking convention in test_analysis_dependencies.py
(OSV's `httpx.post`) and test_sandbox.py (the Docker SDK client).
"""

import dataclasses

import anthropic
import httpx
import pytest

import app.analysis.ai.anthropic_provider as provider_module
from app.analysis.ai.explanation_provider import (
    AIExplanationError,
    AIExplanationTimeoutError,
    ExplanationInput,
    FindingSummary,
)

_FAKE_REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _fake_response(status_code: int) -> httpx.Response:
    return httpx.Response(status_code, request=_FAKE_REQUEST)


class _FakeTextBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _FakeMessage:
    def __init__(self, text):
        self.content = [_FakeTextBlock(text)]


class _FakeMessages:
    def __init__(self, create_fn):
        self._create_fn = create_fn
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._create_fn(**kwargs)


class _FakeClient:
    def __init__(self, create_fn):
        self.messages = _FakeMessages(create_fn)


def _patch_client(monkeypatch, create_fn):
    fake_client = _FakeClient(create_fn)
    monkeypatch.setattr(provider_module.anthropic, "Anthropic", lambda **kwargs: fake_client)
    return fake_client


@pytest.fixture()
def sample_input() -> ExplanationInput:
    return ExplanationInput(
        signals={"deploymentConfidence": 72, "validationStatus": "Ready for Staging", "securityScore": 85},
        findings=[
            FindingSummary(
                id="f1",
                severity="high",
                category="security",
                title="Hardcoded secret detected",
                description="A credential-looking string was found in a config file.",
                effort="Small",
                source_tool="bandit",
            )
        ],
        stage_summaries={"static_analysis": {"files_scanned": 3}},
    )


@pytest.fixture(autouse=True)
def _configured_key(monkeypatch):
    monkeypatch.setattr(provider_module.settings, "anthropic_api_key", "test-key")


def test_explanation_input_has_no_source_code_field(sample_input):
    field_names = {f.name for f in dataclasses.fields(ExplanationInput)}
    assert field_names == {"signals", "findings", "stage_summaries"}
    finding_field_names = {f.name for f in dataclasses.fields(FindingSummary)}
    assert "file_contents" not in finding_field_names
    assert "source_code" not in finding_field_names


def test_request_uses_configured_model_and_includes_structured_input(monkeypatch, sample_input):
    monkeypatch.setattr(provider_module.settings, "anthropic_model", "claude-sonnet-5")
    monkeypatch.setattr(provider_module.settings, "ai_explanation_max_tokens", 512)

    fake_client = _patch_client(
        monkeypatch, lambda **kwargs: _FakeMessage('{"summary": "ok", "prioritized_findings": []}')
    )

    provider_module.AnthropicExplanationProvider().explain(sample_input)

    assert len(fake_client.messages.calls) == 1
    call = fake_client.messages.calls[0]
    assert call["model"] == "claude-sonnet-5"
    assert call["max_tokens"] == 512
    prompt = call["messages"][0]["content"]
    assert "Hardcoded secret detected" in prompt
    assert "deploymentConfidence" in prompt
    assert "72" in prompt


def test_successful_response_is_parsed_into_explanation_output(monkeypatch, sample_input):
    _patch_client(
        monkeypatch,
        lambda **kwargs: _FakeMessage(
            '{"summary": "The project is close to production ready.", '
            '"prioritized_findings": ["Hardcoded secret detected"]}'
        ),
    )

    output = provider_module.AnthropicExplanationProvider().explain(sample_input)

    assert output.summary == "The project is close to production ready."
    assert output.prioritized_findings == ["Hardcoded secret detected"]


def test_malformed_json_falls_back_to_raw_text_summary(monkeypatch, sample_input):
    _patch_client(monkeypatch, lambda **kwargs: _FakeMessage("This is not JSON at all."))

    output = provider_module.AnthropicExplanationProvider().explain(sample_input)

    assert output.summary == "This is not JSON at all."
    assert output.prioritized_findings == []


def test_json_missing_summary_field_falls_back_to_raw_text(monkeypatch, sample_input):
    _patch_client(monkeypatch, lambda **kwargs: _FakeMessage('{"unexpected": "shape"}'))

    output = provider_module.AnthropicExplanationProvider().explain(sample_input)

    assert output.summary == '{"unexpected": "shape"}'
    assert output.prioritized_findings == []


def test_empty_response_raises_ai_explanation_error(monkeypatch, sample_input):
    _patch_client(monkeypatch, lambda **kwargs: _FakeMessage(""))

    with pytest.raises(AIExplanationError):
        provider_module.AnthropicExplanationProvider().explain(sample_input)


def test_missing_api_key_raises_before_any_network_call(monkeypatch, sample_input):
    monkeypatch.setattr(provider_module.settings, "anthropic_api_key", None)
    calls = []
    monkeypatch.setattr(
        provider_module.anthropic, "Anthropic", lambda **kwargs: calls.append(kwargs) or _FakeClient(lambda **kw: None)
    )

    with pytest.raises(AIExplanationError):
        provider_module.AnthropicExplanationProvider().explain(sample_input)

    assert calls == []


def test_api_timeout_error_maps_to_timeout_specifically(monkeypatch, sample_input):
    def _raise(**kwargs):
        raise anthropic.APITimeoutError(request=_FAKE_REQUEST)

    _patch_client(monkeypatch, _raise)

    with pytest.raises(AIExplanationTimeoutError):
        provider_module.AnthropicExplanationProvider().explain(sample_input)


@pytest.mark.parametrize(
    "make_exc",
    [
        lambda: anthropic.RateLimitError("rate limited", response=_fake_response(429), body=None),
        lambda: anthropic.APIConnectionError(request=_FAKE_REQUEST),
        lambda: anthropic.InternalServerError("server error", response=_fake_response(500), body=None),
        lambda: anthropic.AuthenticationError("bad key", response=_fake_response(401), body=None),
        lambda: anthropic.BadRequestError("bad request", response=_fake_response(400), body=None),
    ],
)
def test_other_anthropic_errors_map_to_generic_ai_explanation_error(monkeypatch, sample_input, make_exc):
    def _raise(**kwargs):
        raise make_exc()

    _patch_client(monkeypatch, _raise)

    with pytest.raises(AIExplanationError) as exc_info:
        provider_module.AnthropicExplanationProvider().explain(sample_input)
    assert not isinstance(exc_info.value, AIExplanationTimeoutError)


def test_error_message_never_contains_the_api_key(monkeypatch, sample_input):
    monkeypatch.setattr(provider_module.settings, "anthropic_api_key", "sk-super-secret-value")

    def _raise(**kwargs):
        raise anthropic.AuthenticationError("bad key", response=_fake_response(401), body=None)

    _patch_client(monkeypatch, _raise)

    with pytest.raises(AIExplanationError) as exc_info:
        provider_module.AnthropicExplanationProvider().explain(sample_input)
    assert "sk-super-secret-value" not in str(exc_info.value)
