"""Tests for X.AI provider implementation."""

import os
from unittest.mock import MagicMock, patch

import pytest

from providers.shared import ProviderType
from providers.xai import XAIModelProvider


class TestXAIProvider:
    """Test X.AI provider functionality."""

    def setup_method(self):
        """Set up clean state before each test."""
        # Clear restriction service cache before each test
        import utils.model_restrictions

        utils.model_restrictions._restriction_service = None

    def teardown_method(self):
        """Clean up after each test to avoid singleton issues."""
        # Clear restriction service cache after each test
        import utils.model_restrictions

        utils.model_restrictions._restriction_service = None

    @patch.dict(os.environ, {"XAI_API_KEY": "test-key"})
    def test_initialization(self):
        """Test provider initialization."""
        provider = XAIModelProvider("test-key")
        assert provider.api_key == "test-key"
        assert provider.get_provider_type() == ProviderType.XAI
        assert provider.base_url == "https://api.x.ai/v1"

    def test_initialization_with_custom_url(self):
        """Test provider initialization with custom base URL."""
        provider = XAIModelProvider("test-key", base_url="https://custom.x.ai/v1")
        assert provider.api_key == "test-key"
        assert provider.base_url == "https://custom.x.ai/v1"

    def test_model_validation(self):
        """Test model name validation."""
        provider = XAIModelProvider("test-key")

        # Test valid models (bare grok/grok4/grok-4 aliases live on flagship grok-4.7)
        assert provider.validate_model_name("grok-4") is True  # alias on grok-4.7
        assert provider.validate_model_name("grok4") is True
        assert provider.validate_model_name("grok") is True
        assert provider.validate_model_name("grok-4.20-0309-non-reasoning") is True
        assert provider.validate_model_name("grok4.20-fast") is True  # alias on grok-4.20-0309-non-reasoning
        assert provider.validate_model_name("grok-4-0709") is True  # retired slug, aliased onto grok-4.3

        # Retired families are no longer advertised (pruned 2026-08-12; all 404 upstream)
        assert provider.validate_model_name("grok-3-fast") is False
        assert provider.validate_model_name("grok-2") is False

        # grok-build-0.1 pruned 2026-12-11 (404 natively); its aliases went with it
        for pruned in ("grok-build-0.1", "grok-build", "grokbuild", "grok-code-fast-1", "grok-code-fast"):
            assert provider.validate_model_name(pruned) is False, pruned

        # Test invalid model
        assert provider.validate_model_name("invalid-model") is False
        assert provider.validate_model_name("gpt-4") is False
        assert provider.validate_model_name("gemini-pro") is False

    def test_resolve_model_name(self):
        """Test model name resolution."""
        provider = XAIModelProvider("test-key")

        # Test shorthand resolution
        assert provider._resolve_model_name("grok") == "grok-4.7"
        assert provider._resolve_model_name("grok4") == "grok-4.7"
        # grok-4.20 non-reasoning aliases resolve to grok-4.20-0309-non-reasoning
        assert provider._resolve_model_name("grok4.20-fast") == "grok-4.20-0309-non-reasoning"
        assert provider._resolve_model_name("grok-4.20-non-reasoning") == "grok-4.20-0309-non-reasoning"

        # Family/retired slugs alias onto current SOTA
        assert provider._resolve_model_name("grok-4") == "grok-4.7"

    def test_get_capabilities_renamed_slug_alias(self):
        """The grok-4.20 beta slug was renamed upstream; the old slug still resolves to the current model."""
        provider = XAIModelProvider("test-key")

        capabilities = provider.get_capabilities("grok-4.20-beta-0309-non-reasoning")
        assert capabilities.model_name == "grok-4.20-0309-non-reasoning"
        assert capabilities.friendly_name == "X.AI (Grok 4.20 Non-Reasoning)"
        assert capabilities.context_window == 1_000_000
        assert capabilities.provider == ProviderType.XAI
        assert not capabilities.supports_extended_thinking
        assert capabilities.supports_system_prompts is True
        assert capabilities.supports_streaming is True
        assert capabilities.supports_function_calling is True

        # Test temperature range
        assert capabilities.temperature_constraint.min_temp == 0.0
        assert capabilities.temperature_constraint.max_temp == 2.0
        assert capabilities.temperature_constraint.default_temp == 0.3

    def test_get_capabilities_grok4_legacy_alias(self):
        """Test that the grok-4 family slug resolves to grok-4.7 capabilities."""
        provider = XAIModelProvider("test-key")

        capabilities = provider.get_capabilities("grok-4")
        assert capabilities.model_name == "grok-4.7"
        assert capabilities.friendly_name == "X.AI (Grok 4.7)"
        assert capabilities.context_window == 500_000
        assert capabilities.provider == ProviderType.XAI
        assert capabilities.supports_extended_thinking is True
        assert capabilities.supports_system_prompts is True
        assert capabilities.supports_streaming is True
        assert capabilities.supports_function_calling is True
        assert capabilities.supports_json_mode is True
        assert capabilities.supports_images is True

        # Test temperature range
        assert capabilities.temperature_constraint.min_temp == 0.0
        assert capabilities.temperature_constraint.max_temp == 2.0
        assert capabilities.temperature_constraint.default_temp == 0.3

    def test_get_capabilities_with_shorthand(self):
        """Test getting model capabilities with shorthand."""
        provider = XAIModelProvider("test-key")

        capabilities = provider.get_capabilities("grok")
        assert capabilities.model_name == "grok-4.7"  # Should resolve to full name
        assert capabilities.context_window == 500_000

        capabilities_fast = provider.get_capabilities("grok4.20-fast")
        assert capabilities_fast.model_name == "grok-4.20-0309-non-reasoning"  # Should resolve to full name

    def test_unsupported_model_capabilities(self):
        """Test error handling for unsupported models."""
        provider = XAIModelProvider("test-key")

        with pytest.raises(ValueError, match="Unsupported model 'invalid-model' for provider xai"):
            provider.get_capabilities("invalid-model")

    def test_extended_thinking_flags(self):
        """X.AI capabilities should expose extended thinking support correctly."""
        provider = XAIModelProvider("test-key")

        # grok-4/grok aliases resolve to grok-4.7 (grok-4.5/grok-4.3 also support reasoning effort)
        thinking_aliases = ["grok-4", "grok", "grok4", "grok-4.5", "grok-4.3", "grok-4.20-0309-reasoning"]
        for alias in thinking_aliases:
            assert provider.get_capabilities(alias).supports_extended_thinking is True

        # Non-reasoning SKUs report no extended thinking
        non_thinking_aliases = ["grok-4.20-0309-non-reasoning", "grok-4.20-non-reasoning", "grok4.20-fast"]
        for alias in non_thinking_aliases:
            assert provider.get_capabilities(alias).supports_extended_thinking is False

    def test_provider_type(self):
        """Test provider type identification."""
        provider = XAIModelProvider("test-key")
        assert provider.get_provider_type() == ProviderType.XAI

    @patch.dict(os.environ, {"XAI_ALLOWED_MODELS": "grok-4.20-0309-non-reasoning"})
    def test_model_restrictions(self):
        """Test model restrictions functionality."""
        # Clear cached restriction service
        import utils.model_restrictions
        from providers.registry import ModelProviderRegistry

        utils.model_restrictions._restriction_service = None
        ModelProviderRegistry.reset_for_testing()

        provider = XAIModelProvider("test-key")

        # grok-4.20-0309-non-reasoning should be allowed
        assert provider.validate_model_name("grok-4.20-0309-non-reasoning") is True
        assert provider.validate_model_name("grok4.20-fast") is True  # alias for grok-4.20-0309-non-reasoning
        # also an alias for grok-4.20-0309-non-reasoning (renamed beta slug)
        assert provider.validate_model_name("grok-4.20-beta-0309-non-reasoning") is True

        # grok should be blocked (resolves to grok-4.7 which is not allowed)
        assert provider.validate_model_name("grok") is False

        # The reasoning sibling should be blocked too
        assert provider.validate_model_name("grok-4.20-0309-reasoning") is False

        # grok-4.3 should be blocked by restrictions
        assert provider.validate_model_name("grok-4.3") is False

    @patch.dict(os.environ, {"XAI_ALLOWED_MODELS": "grok,grok-4.20-0309-non-reasoning"})
    def test_multiple_model_restrictions(self):
        """Restrictions should allow a mix of aliases and canonical names."""
        # Clear cached restriction service
        import utils.model_restrictions
        from providers.registry import ModelProviderRegistry

        utils.model_restrictions._restriction_service = None
        ModelProviderRegistry.reset_for_testing()

        provider = XAIModelProvider("test-key")

        # Shorthand "grok" should be allowed (alias itself is in the allow-list)
        assert provider.validate_model_name("grok") is True

        # "grok-4.20-0309-non-reasoning" should be allowed (explicitly listed)
        assert provider.validate_model_name("grok-4.20-0309-non-reasoning") is True

        # Shorthand "grok4.20-fast" should be allowed (resolves to grok-4.20-0309-non-reasoning)
        assert provider.validate_model_name("grok4.20-fast") is True

        # grok-4.3 should not be allowed (not in restriction list)
        assert provider.validate_model_name("grok-4.3") is False

    @patch.dict(os.environ, {"XAI_ALLOWED_MODELS": "grok,grok-4.20-0309-non-reasoning,grok-4.3"})
    def test_both_shorthand_and_full_name_allowed(self):
        """Test that aliases and canonical names can be allowed together."""
        # Clear cached restriction service
        import utils.model_restrictions

        utils.model_restrictions._restriction_service = None

        provider = XAIModelProvider("test-key")

        # Shorthand "grok" and full name "grok-4.3" both allowed
        assert provider.validate_model_name("grok") is True  # Alias in allow-list (resolves to grok-4.7)
        assert provider.validate_model_name("grok-4.3") is True
        assert provider.validate_model_name("grok-4.20-0309-non-reasoning") is True

        # grok-4.5 should not be allowed
        assert provider.validate_model_name("grok-4.5") is False

    @patch.dict(os.environ, {"XAI_ALLOWED_MODELS": ""})
    def test_empty_restrictions_allows_all(self):
        """Test that empty restrictions allow all models."""
        # Clear cached restriction service
        import utils.model_restrictions

        utils.model_restrictions._restriction_service = None

        provider = XAIModelProvider("test-key")

        assert provider.validate_model_name("grok-4.3") is True
        assert provider.validate_model_name("grok-4.20-0309-non-reasoning") is True
        assert provider.validate_model_name("grok") is True
        assert provider.validate_model_name("grok4") is True

    def test_friendly_name(self):
        """Test friendly name constant."""
        provider = XAIModelProvider("test-key")
        assert provider.FRIENDLY_NAME == "X.AI"

        capabilities = provider.get_capabilities("grok-4.20-0309-non-reasoning")
        assert capabilities.friendly_name == "X.AI (Grok 4.20 Non-Reasoning)"

    def test_supported_models_structure(self):
        """Test that MODEL_CAPABILITIES has the correct structure."""
        provider = XAIModelProvider("test-key")

        # Check that all expected base models are present
        assert "grok-4.7" in provider.MODEL_CAPABILITIES
        assert "grok-4.6" in provider.MODEL_CAPABILITIES
        assert "grok-4.5" in provider.MODEL_CAPABILITIES
        assert "grok-4.3" in provider.MODEL_CAPABILITIES
        assert "grok-4.20-0309-reasoning" in provider.MODEL_CAPABILITIES
        assert "grok-4.20-0309-non-reasoning" in provider.MODEL_CAPABILITIES

        # Retired families pruned 2026-08-12
        assert "grok-3-fast" not in provider.MODEL_CAPABILITIES
        assert "grok-2" not in provider.MODEL_CAPABILITIES
        # grok-build-0.1 pruned 2026-12-11 (404 natively)
        assert "grok-build-0.1" not in provider.MODEL_CAPABILITIES

        # Check model configs have required fields
        from providers.shared import ModelCapabilities

        grok43_config = provider.MODEL_CAPABILITIES["grok-4.3"]
        assert isinstance(grok43_config, ModelCapabilities)
        assert hasattr(grok43_config, "context_window")
        assert hasattr(grok43_config, "supports_extended_thinking")
        assert hasattr(grok43_config, "aliases")
        assert grok43_config.context_window == 1_000_000
        assert grok43_config.supports_extended_thinking is True

        # Bare grok/grok4/grok-4 aliases live on flagship grok-4.7; retired grok-4-0709 stays on grok-4.3
        grok47_config = provider.MODEL_CAPABILITIES["grok-4.7"]
        assert grok47_config.context_window == 500_000
        assert grok47_config.supports_extended_thinking is True
        assert "grok" in grok47_config.aliases
        assert "grok4" in grok47_config.aliases
        assert "grok-4" in grok47_config.aliases
        assert "grok-4-0709" in grok43_config.aliases

        # grok-4.6 demoted to a pinned-only entry (no bare aliases)
        grok46_config = provider.MODEL_CAPABILITIES["grok-4.6"]
        assert grok46_config.context_window == 500_000
        assert "grok" not in grok46_config.aliases
        assert "grok4.6" in grok46_config.aliases

        # grok-4.5 demoted to a pinned-only entry (no bare aliases)
        grok45_config = provider.MODEL_CAPABILITIES["grok-4.5"]
        assert grok45_config.context_window == 500_000
        assert "grok" not in grok45_config.aliases

        # The grok-4.20 beta slug was renamed upstream; the old slug aliases onto the current model
        non_reasoning_config = provider.MODEL_CAPABILITIES["grok-4.20-0309-non-reasoning"]
        assert non_reasoning_config.context_window == 1_000_000
        assert non_reasoning_config.supports_extended_thinking is False
        assert "grok4.20-fast" in non_reasoning_config.aliases
        assert "grok-4.20-beta-0309-non-reasoning" in non_reasoning_config.aliases

        # grok-build-0.1's aliases went with it: no live model carries them
        pruned_aliases = {"grok-build", "grokbuild", "grok-code-fast-1", "grok-code-fast", "grok-code-fast-1-0825"}
        for config in provider.MODEL_CAPABILITIES.values():
            assert pruned_aliases.isdisjoint(config.aliases), config.model_name

    @patch("providers.openai_compatible.OpenAI")
    def test_generate_content_resolves_alias_before_api_call(self, mock_openai_class):
        """Test that generate_content resolves aliases before making API calls.

        This is the CRITICAL test that ensures aliases like 'grok' get resolved
        to the flagship model before being sent to X.AI API.
        """
        # Set up mock OpenAI client
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        # Mock the completion response
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Test response"
        mock_response.choices[0].finish_reason = "stop"
        mock_response.model = "grok-4.7"  # API returns the resolved model name
        mock_response.id = "test-id"
        mock_response.created = 1234567890
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        mock_client.chat.completions.create.return_value = mock_response

        provider = XAIModelProvider("test-key")

        # Call generate_content with alias 'grok'
        result = provider.generate_content(
            prompt="Test prompt",
            model_name="grok",
            temperature=0.7,  # This should be resolved to "grok-4.7"
        )

        # Verify the API was called with the RESOLVED model name
        mock_client.chat.completions.create.assert_called_once()
        call_kwargs = mock_client.chat.completions.create.call_args[1]

        # CRITICAL ASSERTION: The API should receive "grok-4.7", not "grok"
        assert call_kwargs["model"] == "grok-4.7", f"Expected 'grok-4.7' but API received '{call_kwargs['model']}'"

        # Verify other parameters
        assert call_kwargs["temperature"] == 0.7
        assert len(call_kwargs["messages"]) == 1
        assert call_kwargs["messages"][0]["role"] == "user"
        assert call_kwargs["messages"][0]["content"] == "Test prompt"

        # Verify response
        assert result.content == "Test response"
        assert result.model_name == "grok-4.7"  # Should be the resolved name

    @patch("providers.openai_compatible.OpenAI")
    def test_generate_content_other_aliases(self, mock_openai_class):
        """Test other alias resolutions in generate_content."""
        from unittest.mock import MagicMock

        # Set up mock
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Test response"
        mock_response.choices[0].finish_reason = "stop"
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15
        mock_client.chat.completions.create.return_value = mock_response

        provider = XAIModelProvider("test-key")

        # Test grok4 -> grok-4.7
        mock_response.model = "grok-4.7"
        provider.generate_content(prompt="Test", model_name="grok4", temperature=0.7)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "grok-4.7"

        # Test grok-4 family slug -> grok-4.7 (follows flagship)
        mock_response.model = "grok-4.7"
        provider.generate_content(prompt="Test", model_name="grok-4", temperature=0.7)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "grok-4.7"

        # Test renamed grok-4.20 beta slug -> grok-4.20-0309-non-reasoning
        mock_response.model = "grok-4.20-0309-non-reasoning"
        provider.generate_content(prompt="Test", model_name="grok-4.20-beta-0309-non-reasoning", temperature=0.7)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "grok-4.20-0309-non-reasoning"
