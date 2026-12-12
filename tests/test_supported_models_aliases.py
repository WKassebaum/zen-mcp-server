"""Test the MODEL_CAPABILITIES aliases structure across all providers."""

from providers.dial import DIALModelProvider
from providers.gemini import GeminiModelProvider
from providers.openai import OpenAIModelProvider
from providers.xai import XAIModelProvider


class TestSupportedModelsAliases:
    """Test that all providers have correctly structured MODEL_CAPABILITIES with aliases."""

    def test_gemini_provider_aliases(self):
        """Test Gemini provider's alias structure."""
        provider = GeminiModelProvider("test-key")

        # Check that all models have ModelCapabilities with aliases
        for model_name, config in provider.MODEL_CAPABILITIES.items():
            assert hasattr(config, "aliases"), f"{model_name} must have aliases attribute"
            assert isinstance(config.aliases, list), f"{model_name} aliases must be a list"

        # Test specific aliases (SOTA Sept 2026: flash→3.8, pro→3.1, flashlite→3.5-lite)
        assert "flash" in provider.MODEL_CAPABILITIES["gemini-3.8-flash"].aliases
        assert "pro" in provider.MODEL_CAPABILITIES["gemini-3.1-pro-preview"].aliases
        assert "flash-2.5" in provider.MODEL_CAPABILITIES["gemini-2.5-flash"].aliases
        assert "flashlite" in provider.MODEL_CAPABILITIES["gemini-3.5-flash-lite"].aliases
        assert "flash-lite" in provider.MODEL_CAPABILITIES["gemini-3.5-flash-lite"].aliases

        # Test alias resolution
        assert provider._resolve_model_name("flash") == "gemini-3.8-flash"
        assert provider._resolve_model_name("pro") == "gemini-3.1-pro-preview"
        assert provider._resolve_model_name("flash-2.5") == "gemini-2.5-flash"
        assert provider._resolve_model_name("flash2.5") == "gemini-2.5-flash"
        assert provider._resolve_model_name("flashlite") == "gemini-3.5-flash-lite"

        # Test case insensitive resolution
        assert provider._resolve_model_name("Flash") == "gemini-3.8-flash"
        assert provider._resolve_model_name("PRO") == "gemini-3.1-pro-preview"

    def test_openai_provider_aliases(self):
        """Test OpenAI provider's alias structure."""
        provider = OpenAIModelProvider("test-key")

        # Check that all models have ModelCapabilities with aliases
        for model_name, config in provider.MODEL_CAPABILITIES.items():
            assert hasattr(config, "aliases"), f"{model_name} must have aliases attribute"
            assert isinstance(config.aliases, list), f"{model_name} aliases must be a list"

        # Test specific aliases
        assert "terra" in provider.MODEL_CAPABILITIES["gpt-6.1-terra"].aliases
        assert "gpt6-luna" in provider.MODEL_CAPABILITIES["gpt-6-luna"].aliases
        assert "gpt5.6-luna" in provider.MODEL_CAPABILITIES["gpt-5.6-luna"].aliases
        assert "sol" in provider.MODEL_CAPABILITIES["gpt-6.2-sol"].aliases
        assert "luna" in provider.MODEL_CAPABILITIES["gpt-6-luna"].aliases
        assert "gpt4.1" in provider.MODEL_CAPABILITIES["gpt-4.1"].aliases
        assert "gpt5.2" in provider.MODEL_CAPABILITIES["gpt-5.2"].aliases
        assert "codex" in provider.MODEL_CAPABILITIES["gpt-5.6-sol"].aliases

        # Test alias resolution
        assert provider._resolve_model_name("luna") == "gpt-6-luna"
        assert provider._resolve_model_name("gpt5.6-luna") == "gpt-5.6-luna"
        assert provider._resolve_model_name("sol") == "gpt-6.2-sol"
        # bare aliases follow the current model; a versioned name still pins the older one
        assert provider._resolve_model_name("gpt-6") == "gpt-6.3-astra"
        assert provider._resolve_model_name("astra") == "gpt-6.3-astra"
        assert provider._resolve_model_name("gpt-6.2") == "gpt-6.2-astra"
        assert provider._resolve_model_name("gpt-6-astra") == "gpt-6-astra"
        assert provider._resolve_model_name("gpt-6-sol") == "gpt-6-sol"
        assert provider._resolve_model_name("gpt-6.1-sol") == "gpt-6.1-sol"
        assert provider._resolve_model_name("terra") == "gpt-6.1-terra"
        assert provider._resolve_model_name("gpt-5.6-terra") == "gpt-5.6-terra"
        assert provider._resolve_model_name("gpt6-luna") == "gpt-6-luna"
        assert provider._resolve_model_name("gpt4.1") == "gpt-4.1"  # gpt4.1 resolves to gpt-4.1
        assert provider._resolve_model_name("gpt5.2") == "gpt-5.2"
        assert provider._resolve_model_name("gpt5.1") == "gpt-5.1"
        assert provider._resolve_model_name("codex") == "gpt-5.6-sol"

        # Test case insensitive resolution
        assert provider._resolve_model_name("Luna") == "gpt-6-luna"
        assert provider._resolve_model_name("GPT5.6-LUNA") == "gpt-5.6-luna"
        assert provider._resolve_model_name("Gpt5.1") == "gpt-5.1"

    def test_xai_provider_aliases(self):
        """Test XAI provider's alias structure."""
        provider = XAIModelProvider("test-key")

        # Check that all models have ModelCapabilities with aliases
        for model_name, config in provider.MODEL_CAPABILITIES.items():
            assert hasattr(config, "aliases"), f"{model_name} must have aliases attribute"
            assert isinstance(config.aliases, list), f"{model_name} aliases must be a list"

        # Test specific aliases (bare grok/grok4/grok-4 now live on flagship grok-4.7)
        assert "grok" in provider.MODEL_CAPABILITIES["grok-4.7"].aliases
        assert "grok4" in provider.MODEL_CAPABILITIES["grok-4.7"].aliases
        assert "grok-4" in provider.MODEL_CAPABILITIES["grok-4.7"].aliases
        assert "grok4.20-fast" in provider.MODEL_CAPABILITIES["grok-4.20-0309-non-reasoning"].aliases
        assert (
            "grok-4.20-beta-0309-non-reasoning" in provider.MODEL_CAPABILITIES["grok-4.20-0309-non-reasoning"].aliases
        )

        # Test alias resolution
        assert provider._resolve_model_name("grok") == "grok-4.7"
        assert provider._resolve_model_name("grok4") == "grok-4.7"
        assert provider._resolve_model_name("grok4.20-fast") == "grok-4.20-0309-non-reasoning"
        assert provider._resolve_model_name("grok-4.20-beta-0309-non-reasoning") == "grok-4.20-0309-non-reasoning"

        # Test case insensitive resolution
        assert provider._resolve_model_name("Grok") == "grok-4.7"
        assert provider._resolve_model_name("GROK4.20-FAST") == "grok-4.20-0309-non-reasoning"

    def test_dial_provider_aliases(self):
        """Test DIAL provider's alias structure."""
        provider = DIALModelProvider("test-key")

        # Check that all models have ModelCapabilities with aliases
        for model_name, config in provider.MODEL_CAPABILITIES.items():
            assert hasattr(config, "aliases"), f"{model_name} must have aliases attribute"
            assert isinstance(config.aliases, list), f"{model_name} aliases must be a list"

        # Test specific aliases
        assert "o3" in provider.MODEL_CAPABILITIES["o3-2025-04-16"].aliases
        assert "o4-mini" in provider.MODEL_CAPABILITIES["o4-mini-2025-04-16"].aliases
        assert "sonnet-4.1" in provider.MODEL_CAPABILITIES["anthropic.claude-sonnet-4.1-20250805-v1:0"].aliases
        assert "opus-4.1" in provider.MODEL_CAPABILITIES["anthropic.claude-opus-4.1-20250805-v1:0"].aliases
        assert "gemini-2.5-pro" in provider.MODEL_CAPABILITIES["gemini-2.5-pro-preview-05-06"].aliases

        # Test alias resolution
        assert provider._resolve_model_name("o3") == "o3-2025-04-16"
        assert provider._resolve_model_name("o4-mini") == "o4-mini-2025-04-16"
        assert provider._resolve_model_name("sonnet-4.1") == "anthropic.claude-sonnet-4.1-20250805-v1:0"
        assert provider._resolve_model_name("opus-4.1") == "anthropic.claude-opus-4.1-20250805-v1:0"

        # Test case insensitive resolution
        assert provider._resolve_model_name("O3") == "o3-2025-04-16"
        assert provider._resolve_model_name("SONNET-4.1") == "anthropic.claude-sonnet-4.1-20250805-v1:0"

    def test_list_models_includes_aliases(self):
        """Test that list_models returns both base models and aliases."""
        # Test Gemini
        gemini_provider = GeminiModelProvider("test-key")
        gemini_models = gemini_provider.list_models(respect_restrictions=False)
        assert "gemini-2.5-flash" in gemini_models
        assert "flash" in gemini_models
        assert "gemini-3.1-pro-preview" in gemini_models
        assert "pro" in gemini_models

        # Test OpenAI
        openai_provider = OpenAIModelProvider("test-key")
        openai_models = openai_provider.list_models(respect_restrictions=False)
        assert "gpt-6-luna" in openai_models
        assert "luna" in openai_models
        assert "gpt-4.1" in openai_models
        assert "gpt4.1" in openai_models

        # Test XAI (grok-2*/grok-3* families pruned 2026-08-12 - all 404 upstream)
        xai_provider = XAIModelProvider("test-key")
        xai_models = xai_provider.list_models(respect_restrictions=False)
        assert "grok-4.3" in xai_models
        assert "grok" in xai_models

        # Test DIAL
        dial_provider = DIALModelProvider("test-key")
        dial_models = dial_provider.list_models(respect_restrictions=False)
        assert "o3-2025-04-16" in dial_models
        assert "o3" in dial_models

    def test_list_models_all_known_variant_includes_aliases(self):
        """Unified list_models should support lowercase, alias-inclusive listings."""
        # Test Gemini
        gemini_provider = GeminiModelProvider("test-key")
        gemini_all = gemini_provider.list_models(
            respect_restrictions=False,
            include_aliases=True,
            lowercase=True,
            unique=True,
        )
        assert "gemini-2.5-flash" in gemini_all
        assert "flash" in gemini_all
        assert "gemini-3.1-pro-preview" in gemini_all
        assert "pro" in gemini_all
        # All should be lowercase
        assert all(model == model.lower() for model in gemini_all)

        # Test OpenAI
        openai_provider = OpenAIModelProvider("test-key")
        openai_all = openai_provider.list_models(
            respect_restrictions=False,
            include_aliases=True,
            lowercase=True,
            unique=True,
        )
        assert "gpt-6-luna" in openai_all
        assert "luna" in openai_all
        assert "gpt-4.1" in openai_all
        assert "gpt4.1" in openai_all
        # All should be lowercase
        assert all(model == model.lower() for model in openai_all)

    def test_no_string_shorthand_in_supported_models(self):
        """Test that no provider has string-based shorthands anymore."""
        providers = [
            GeminiModelProvider("test-key"),
            OpenAIModelProvider("test-key"),
            XAIModelProvider("test-key"),
            DIALModelProvider("test-key"),
        ]

        for provider in providers:
            for model_name, config in provider.MODEL_CAPABILITIES.items():
                # All values must be ModelCapabilities objects, not strings or dicts
                from providers.shared import ModelCapabilities

                assert isinstance(config, ModelCapabilities), (
                    f"{provider.__class__.__name__}.MODEL_CAPABILITIES['{model_name}'] "
                    f"must be a ModelCapabilities object, not {type(config).__name__}"
                )

    def test_resolve_returns_original_if_not_found(self):
        """Test that _resolve_model_name returns original name if alias not found."""
        providers = [
            GeminiModelProvider("test-key"),
            OpenAIModelProvider("test-key"),
            XAIModelProvider("test-key"),
            DIALModelProvider("test-key"),
        ]

        for provider in providers:
            # Test with unknown model name
            assert provider._resolve_model_name("unknown-model") == "unknown-model"
            assert provider._resolve_model_name("gpt-4") == "gpt-4"
            assert provider._resolve_model_name("claude-3") == "claude-3"
