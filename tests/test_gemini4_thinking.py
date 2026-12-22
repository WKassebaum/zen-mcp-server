"""Gemini 4 thinking levels and long decode: what zen sends natively and through OpenRouter.

A hard prompt can think past one request's 64K output on Gemini 4, and without long decode the answer ends
MAX_TOKENS with no text (measured 2026-12-11). zen sends a thinking level and lets google-genai continue the answer.
"""

from unittest.mock import Mock, patch

import pytest
from google.genai import types

import providers.gemini as gemini_module
from providers.gemini import LEGACY_SDK_THINKING_CAP, GeminiModelProvider
from providers.openrouter import OpenRouterProvider

needs_long_decode = pytest.mark.skipif(
    not gemini_module._SDK_HAS_LONG_DECODE,
    reason="needs google-genai >= 2.30.1 (zen's floor); older SDKs take the fallback",
)


def _level(config: types.GenerateContentConfig):
    """The thinking level sent, None when there is none or the SDK predates thinking levels (1.52)."""
    return getattr(config.thinking_config, "thinking_level", None)


def _gemini_config(model_name: str, **kwargs) -> types.GenerateContentConfig:
    """The GenerateContentConfig the native provider sends for one call."""
    response = Mock()
    response.text = "ok"
    candidate = Mock()
    candidate.finish_reason = "STOP"
    response.candidates = [candidate]
    response.usage_metadata = None
    client = Mock()
    client.models.generate_content.return_value = response
    with patch("google.genai.Client", return_value=client):
        GeminiModelProvider(api_key="test-key").generate_content(prompt="hi", model_name=model_name, **kwargs)
    return client.models.generate_content.call_args.kwargs["config"]


@pytest.mark.parametrize(
    "mode, carbon, neon",
    [
        ("minimal", "low", "low"),  # below the lowest level offered: the lowest
        ("low", "low", "low"),
        ("medium", "medium", "medium"),
        ("high", "high", "high"),
        ("max", "high", "xhigh"),  # Carbon has no xhigh: the nearest level below
        (None, None, None),  # no mode: the model's own default
        ("unknown", None, None),
    ],
)
def test_thinking_modes_map_onto_each_models_levels(mode, carbon, neon):
    provider = GeminiModelProvider(api_key="test-key")
    assert provider.get_capabilities("gemini-4-carbon").thinking_level_for(mode) == carbon
    assert provider.get_capabilities("gemini-4-neon").thinking_level_for(mode) == neon


def test_helium_takes_minimal():
    provider = GeminiModelProvider(api_key="test-key")
    assert provider.get_capabilities("gemini-helium").thinking_level_for("minimal") == "minimal"


@needs_long_decode
def test_helium_minimal_is_a_level_the_sdk_knows():
    config = _gemini_config("gemini-helium", thinking_mode="minimal")
    assert config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL


def test_models_without_levels_get_no_level():
    provider = GeminiModelProvider(api_key="test-key")
    assert provider.get_capabilities("gemini-3.8-flash").thinking_level_for("high") is None


@needs_long_decode
def test_gemini_4_gets_a_thinking_level_and_long_decode():
    config = _gemini_config("gemini-4-carbon", thinking_mode="high")
    assert config.thinking_config.thinking_level == types.ThinkingLevel.HIGH
    assert config.thinking_config.thinking_budget is None
    assert config.max_output_tokens == 262_144
    assert config.automatic_continuation is True


@needs_long_decode
def test_a_callers_output_limit_is_kept():
    config = _gemini_config("gemini-4-hydrogen", thinking_mode="medium", max_output_tokens=4_000)
    assert config.thinking_config.thinking_level == types.ThinkingLevel.MEDIUM
    assert config.max_output_tokens == 4_000
    assert config.automatic_continuation is True


@needs_long_decode
def test_max_on_a_model_with_xhigh_asks_for_xhigh_only_where_the_sdk_has_it():
    config = _gemini_config("gemini-4-neon", thinking_mode="max")
    expected = types.ThinkingLevel.XHIGH if hasattr(types.ThinkingLevel, "XHIGH") else types.ThinkingLevel.HIGH
    assert config.thinking_config.thinking_level == expected


def test_gemini_3_keeps_its_thinking_budget():
    config = _gemini_config("gemini-3.8-flash", thinking_mode="medium")
    assert config.thinking_config.thinking_budget == int(32768 * GeminiModelProvider.THINKING_BUDGETS["medium"])
    assert _level(config) is None
    assert config.max_output_tokens is None


def test_an_sdk_that_cannot_continue_falls_back_to_a_small_budget(monkeypatch):
    monkeypatch.setattr(gemini_module, "_SDK_HAS_LONG_DECODE", False)
    config = _gemini_config("gemini-4-carbon", thinking_mode="high")
    assert config.thinking_config.thinking_budget == int(
        LEGACY_SDK_THINKING_CAP * GeminiModelProvider.THINKING_BUDGETS["high"]
    )
    assert _level(config) is None
    assert config.max_output_tokens is None


def _effort(provider, model, mode):
    return provider._chat_request_options(provider.get_capabilities(model), mode)["extra_body"]["reasoning"]["effort"]


def test_openrouter_offers_only_levels_that_fit_one_request():
    # OpenRouter does not continue long-decode answers: Carbon stays at low, Neon and Hydrogen at medium or below.
    provider = OpenRouterProvider(api_key="test-key")
    for mode in ("low", "medium", "high", "max", None):
        assert _effort(provider, "google/gemini-4-carbon", mode) == "low"
    assert _effort(provider, "google/gemini-4-hydrogen", "max") == "medium"
    assert _effort(provider, "google/gemini-4-neon", "high") == "medium"
    assert _effort(provider, "google/gemini-4-neon", "low") == "low"
    assert _effort(provider, "google/gemini-4-hydrogen", None) == "medium"  # no mode: medium, not the model's high
    assert provider._chat_request_options(provider.get_capabilities("google/gemini-3.8-flash"), "high") == {}


def test_openrouter_request_carries_the_effort_beside_other_extra_body_options():
    provider = OpenRouterProvider(api_key="test-key")
    response = Mock()
    response.choices = [Mock(message=Mock(content="ok", tool_calls=None), finish_reason="stop")]
    response.usage = None
    response.model = "google/gemini-4-carbon"
    response.id = "x"
    response.created = 0
    client = Mock()
    client.chat.completions.create.return_value = response
    with patch.object(OpenRouterProvider, "client", new=client):
        provider.generate_content(prompt="hi", model_name="google/gemini-4-neon", thinking_mode="medium")
    sent = client.chat.completions.create.call_args.kwargs
    assert sent["extra_body"]["reasoning"] == {"effort": "medium"}


def test_usage_counts_thinking_as_output():
    # Measured shape of a long-decode answer (gemini-4-carbon, high, 2026-12-12): the input of every continuation
    # request is billed, and the thinking is reported apart from the answer's own tokens.
    metadata = Mock(
        spec=["prompt_token_count", "candidates_token_count", "thoughts_token_count", "cached_content_token_count"]
    )
    metadata.prompt_token_count = 98_505
    metadata.candidates_token_count = 4
    metadata.thoughts_token_count = 70_000
    metadata.cached_content_token_count = 32_836
    response = Mock(usage_metadata=metadata)
    usage = GeminiModelProvider(api_key="test-key")._extract_usage(response)
    assert usage == {
        "input_tokens": 98_505,
        "output_tokens": 70_004,
        "thinking_tokens": 70_000,
        "total_tokens": 168_509,
        "cached_input_tokens": 32_836,
    }


def test_usage_without_thinking_is_unchanged():
    metadata = Mock(spec=["prompt_token_count", "candidates_token_count", "thoughts_token_count"])
    metadata.prompt_token_count = 10
    metadata.candidates_token_count = 20
    metadata.thoughts_token_count = None
    usage = GeminiModelProvider(api_key="test-key")._extract_usage(Mock(usage_metadata=metadata))
    assert usage == {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}
