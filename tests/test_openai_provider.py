"""Tests for OpenAI provider implementation."""

import os
from unittest.mock import MagicMock, patch

from providers.openai import OpenAIModelProvider
from providers.shared import ProviderType


class TestOpenAIProvider:
    """Test OpenAI provider functionality."""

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

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_initialization(self):
        """Test provider initialization."""
        provider = OpenAIModelProvider("test-key")
        assert provider.api_key == "test-key"
        assert provider.get_provider_type() == ProviderType.OPENAI
        assert provider.base_url == "https://api.openai.com/v1"

    def test_initialization_with_custom_url(self):
        """Test provider initialization with custom base URL."""
        provider = OpenAIModelProvider("test-key", base_url="https://custom.openai.com/v1")
        assert provider.api_key == "test-key"
        assert provider.base_url == "https://custom.openai.com/v1"

    def test_model_validation(self):
        """Test model name validation."""
        provider = OpenAIModelProvider("test-key")

        # Test valid models
        assert provider.validate_model_name("gpt-6.3-astra") is True
        assert provider.validate_model_name("gpt-6-luna") is True
        assert provider.validate_model_name("gpt-6-sol") is True
        # o3-pro was pruned 2026-09-26: the OpenAI API no longer serves it
        assert provider.validate_model_name("o3-pro") is False
        assert provider.validate_model_name("gpt-6.1-terra") is True
        assert provider.validate_model_name("gpt-4.1") is True
        assert provider.validate_model_name("gpt-5.1") is True
        assert provider.validate_model_name("gpt-5.2") is True
        # Pruned 2026-12-11: every call 404s upstream ("has been deprecated" / "model_not_found")
        for pruned in ("gpt-5", "gpt-5-mini", "gpt-5-nano", "o3", "o3-mini", "o4-mini"):
            assert provider.validate_model_name(pruned) is False, pruned
        # The native Codex models were shut down 2026-07-23 (model_not_found) and pruned
        # from the native catalog; OpenRouter still serves openai/gpt-5.1-codex(-mini).
        assert provider.validate_model_name("gpt-5.1-codex") is False
        assert provider.validate_model_name("gpt-5.1-codex-mini") is False
        assert provider.validate_model_name("gpt-5-codex") is False

        # Test valid aliases
        assert provider.validate_model_name("luna") is True
        assert provider.validate_model_name("terra") is True
        assert provider.validate_model_name("sol") is True
        assert provider.validate_model_name("gpt4.1") is True
        assert provider.validate_model_name("gpt6") is True
        assert provider.validate_model_name("gpt6-luna") is True
        assert provider.validate_model_name("gpt6.1-terra") is True
        assert provider.validate_model_name("gpt5.2") is True
        assert provider.validate_model_name("gpt5.1") is True
        assert provider.validate_model_name("codex") is True  # now served by gpt-5.6-sol
        assert provider.validate_model_name("gpt5.1-codex") is False
        assert provider.validate_model_name("codex-mini") is False
        # The pruned models' aliases went with them; none was moved onto another model
        for pruned_alias in ("mini", "nano", "o3mini", "o4mini", "gpt5", "gpt5-mini", "gpt5mini", "gpt5nano"):
            assert provider.validate_model_name(pruned_alias) is False, pruned_alias

        # Test invalid model
        assert provider.validate_model_name("invalid-model") is False
        assert provider.validate_model_name("gpt-4") is False
        assert provider.validate_model_name("gemini-pro") is False

    def test_resolve_model_name(self):
        """Test model name resolution."""
        provider = OpenAIModelProvider("test-key")

        # Test shorthand resolution
        assert provider._resolve_model_name("luna") == "gpt-6-luna"
        assert provider._resolve_model_name("terra") == "gpt-6.1-terra"
        assert provider._resolve_model_name("sol") == "gpt-6.2-sol"
        assert provider._resolve_model_name("gpt4.1") == "gpt-4.1"
        assert provider._resolve_model_name("gpt6") == "gpt-6.3-astra"
        assert provider._resolve_model_name("gpt6-luna") == "gpt-6-luna"
        assert provider._resolve_model_name("gpt6.1-terra") == "gpt-6.1-terra"
        assert provider._resolve_model_name("gpt5.2") == "gpt-5.2"
        assert provider._resolve_model_name("gpt5.1") == "gpt-5.1"
        assert provider._resolve_model_name("codex") == "gpt-5.6-sol"

        # Test full name passthrough
        assert provider._resolve_model_name("gpt-6.3-astra") == "gpt-6.3-astra"
        assert provider._resolve_model_name("gpt-6-luna") == "gpt-6-luna"
        assert provider._resolve_model_name("gpt-5.5-pro") == "gpt-5.5-pro"
        assert provider._resolve_model_name("gpt-6.1-terra") == "gpt-6.1-terra"
        assert provider._resolve_model_name("gpt-4.1") == "gpt-4.1"
        assert provider._resolve_model_name("gpt-6.2-sol") == "gpt-6.2-sol"
        assert provider._resolve_model_name("gpt-5.6-luna") == "gpt-5.6-luna"
        assert provider._resolve_model_name("gpt-5.2") == "gpt-5.2"
        assert provider._resolve_model_name("gpt-5.1") == "gpt-5.1"

    def test_get_capabilities_with_alias(self):
        """Test getting model capabilities with alias resolves correctly."""
        provider = OpenAIModelProvider("test-key")

        capabilities = provider.get_capabilities("luna")
        assert capabilities.model_name == "gpt-6-luna"
        assert capabilities.friendly_name == "OpenAI (GPT-6 Luna)"
        assert capabilities.context_window == 1_050_000
        assert capabilities.provider == ProviderType.OPENAI

    def test_get_capabilities_gpt52(self):
        """Test GPT-5.2 capabilities reflect new metadata."""
        provider = OpenAIModelProvider("test-key")

        capabilities = provider.get_capabilities("gpt-5.2")
        assert capabilities.model_name == "gpt-5.2"
        assert capabilities.supports_streaming is True
        assert capabilities.supports_function_calling is True
        assert capabilities.supports_json_mode is True
        assert capabilities.allow_code_generation is True

    def test_shut_down_codex_models_not_in_native_catalog(self):
        """gpt-5-codex, gpt-5.1-codex and gpt-5.1-codex-mini return model_not_found natively.

        They were pruned from conf/openai_models.json and every route list, so neither
        explicit requests nor auto mode can send them to the native OpenAI API.
        """
        from tools.models import ToolModelCategory

        provider = OpenAIModelProvider("test-key")
        shut_down = {"gpt-5-codex", "gpt-5.1-codex", "gpt-5.1-codex-mini"}

        assert shut_down.isdisjoint(provider.MODEL_CAPABILITIES)
        # Codex IDs listed first: if any route list still named one, it would win over gpt-5.2
        # (gpt-5.2 is on all three route lists, near the end of each)
        allowed = ["gpt-5.1-codex", "gpt-5-codex", "gpt-5.1-codex-mini", "gpt-5.2"]
        for category in ToolModelCategory:
            assert provider.get_preferred_model(category, allowed) == "gpt-5.2"

    @patch("providers.openai_compatible.OpenAI")
    def test_generate_content_resolves_alias_before_api_call(self, mock_openai_class):
        """Test that generate_content resolves aliases before making API calls.

        This is the CRITICAL test that was missing - verifying that aliases
        like 'gpt4.1' get resolved to 'gpt-4.1' before being sent to OpenAI API.
        """
        # Set up mock OpenAI client
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        # Mock the completion response
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Test response"
        mock_response.choices[0].finish_reason = "stop"
        mock_response.model = "gpt-4.1-2025-04-14"  # API returns the resolved model name
        mock_response.id = "test-id"
        mock_response.created = 1234567890
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        mock_client.chat.completions.create.return_value = mock_response

        provider = OpenAIModelProvider("test-key")

        # Call generate_content with alias 'gpt4.1' (resolves to gpt-4.1, supports temperature)
        result = provider.generate_content(
            prompt="Test prompt",
            model_name="gpt4.1",
            temperature=1.0,  # This should be resolved to "gpt-4.1"
        )

        # Verify the API was called with the RESOLVED model name
        mock_client.chat.completions.create.assert_called_once()
        call_kwargs = mock_client.chat.completions.create.call_args[1]

        # CRITICAL ASSERTION: The API should receive "gpt-4.1", not "gpt4.1"
        assert call_kwargs["model"] == "gpt-4.1", f"Expected 'gpt-4.1' but API received '{call_kwargs['model']}'"

        # Verify other parameters (gpt-4.1 supports temperature unlike the fixed-temperature reasoning models)
        assert call_kwargs["temperature"] == 1.0
        assert len(call_kwargs["messages"]) == 1
        assert call_kwargs["messages"][0]["role"] == "user"
        assert call_kwargs["messages"][0]["content"] == "Test prompt"

        # Verify response
        assert result.content == "Test response"
        assert result.model_name == "gpt-4.1"  # Should be the resolved name

    @patch("providers.openai_compatible.OpenAI")
    def test_generate_content_other_aliases(self, mock_openai_class):
        """Test other alias resolutions in generate_content."""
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

        provider = OpenAIModelProvider("test-key")

        # Test gpt5.4 -> gpt-5.4 (a Chat Completions model)
        mock_response.model = "gpt-5.4"
        provider.generate_content(prompt="Test", model_name="gpt5.4", temperature=1.0)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "gpt-5.4"

        # Test gpt5.6-luna -> gpt-5.6-luna (a Chat Completions model)
        mock_response.model = "gpt-5.6-luna"
        provider.generate_content(prompt="Test", model_name="gpt5.6-luna", temperature=1.0)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "gpt-5.6-luna"

    @patch("providers.openai_compatible.OpenAI")
    def test_generate_content_no_alias_passthrough(self, mock_openai_class):
        """Test that full model names pass through unchanged."""
        # Set up mock
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Test response"
        mock_response.choices[0].finish_reason = "stop"
        mock_response.model = "gpt-5.5"
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15
        mock_client.chat.completions.create.return_value = mock_response

        provider = OpenAIModelProvider("test-key")

        # Test full model name passes through unchanged (use gpt-5.5, a chat-completions model)
        provider.generate_content(prompt="Test", model_name="gpt-5.5", temperature=1.0)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "gpt-5.5"  # Should be unchanged

    def test_extended_thinking_capabilities(self):
        """Thinking-mode support should be reflected via ModelCapabilities."""
        provider = OpenAIModelProvider("test-key")

        supported_aliases = [
            "gpt-6-luna",
            "gpt-6.1-terra",
            "gpt-5.1",
            "gpt6-luna",
            "gpt6.1-terra",
            "gpt5.1",
            "gpt5.2",
            "luna",  # resolves to gpt-6-luna
            "terra",  # resolves to gpt-6.1-terra
            "sol",  # resolves to gpt-6.2-sol
        ]
        for alias in supported_aliases:
            assert provider.get_capabilities(alias).supports_extended_thinking is True

        # gpt-4.1 is the only native OpenAI model without extended thinking
        unsupported_aliases = ["gpt-4.1", "gpt4.1"]
        for alias in unsupported_aliases:
            assert provider.get_capabilities(alias).supports_extended_thinking is False

        # Invalid models should not validate, treat as unsupported
        assert not provider.validate_model_name("invalid-model")

    @patch("providers.openai_compatible.OpenAI")
    def test_responses_api_model_routes_to_responses_endpoint(self, mock_openai_class):
        """Test that a Responses-API model (gpt-6-luna) routes to the /v1/responses endpoint (mock test)."""
        # Set up mock for OpenAI client responses endpoint
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client

        mock_response = MagicMock()
        # Responses API format: direct output_text field
        mock_response.output_text = "4"
        mock_response.model = "gpt-6-luna"
        mock_response.id = "test-id"
        mock_response.created_at = 1234567890
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        mock_client.responses.create.return_value = mock_response

        provider = OpenAIModelProvider("test-key")

        # Generate content with a Responses-API model
        result = provider.generate_content(prompt="What is 2 + 2?", model_name="gpt-6-luna", temperature=1.0)

        # Verify responses.create was called
        mock_client.responses.create.assert_called_once()
        call_args = mock_client.responses.create.call_args[1]
        assert call_args["model"] == "gpt-6-luna"
        assert call_args["input"][0]["role"] == "user"
        assert "What is 2 + 2?" in call_args["input"][0]["content"][0]["text"]

        # Verify the response
        assert result.content == "4"
        assert result.model_name == "gpt-6-luna"
        assert result.metadata["endpoint"] == "responses"

    @patch("providers.openai_compatible.OpenAI")
    def test_non_o3_pro_uses_chat_completions(self, mock_openai_class):
        """Test that non-Responses-API models use the standard chat completions endpoint."""
        # Set up mock
        mock_client = MagicMock()
        mock_openai_class.return_value = mock_client
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Test response"
        mock_response.choices[0].finish_reason = "stop"
        mock_response.model = "gpt-5.5"
        mock_response.id = "test-id"
        mock_response.created = 1234567890
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15
        mock_client.chat.completions.create.return_value = mock_response

        provider = OpenAIModelProvider("test-key")

        # Generate content with gpt-5.5 (a chat-completions model)
        result = provider.generate_content(prompt="Test prompt", model_name="gpt-5.5", temperature=1.0)

        # Verify chat.completions.create was called
        mock_client.chat.completions.create.assert_called_once()

        # Verify the response
        assert result.content == "Test response"
        assert result.model_name == "gpt-5.5"
