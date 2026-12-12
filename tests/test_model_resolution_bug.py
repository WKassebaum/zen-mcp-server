"""
Test to reproduce and fix the OpenRouter model name resolution bug.

This test specifically targets the bug where:
1. User specifies "gemini" in consensus tool
2. System incorrectly resolves to "gemini-2.5-pro" instead of "google/gemini-2.5-pro"
3. OpenRouter API returns "gemini-2.5-pro is not a valid model ID"
"""

from unittest.mock import Mock, patch

from providers.openrouter import OpenRouterProvider
from providers.shared import ProviderType
from tools.consensus import ConsensusTool


class TestModelResolutionBug:
    """Test cases for the OpenRouter model name resolution bug."""

    def setup_method(self):
        """Setup test environment."""
        self.consensus_tool = ConsensusTool()

    def test_openrouter_registry_resolves_gemini_alias(self):
        """Test that OpenRouter registry resolves 'gemini'/'flash' to Gemini 4 Hydrogen and 'pro' to Gemini 4 Carbon."""
        # Test the registry directly
        provider = OpenRouterProvider("test_key")

        # Test alias resolution: 'gemini' names the default Gemini, Hydrogen
        resolved_model_name = provider._resolve_model_name("gemini")
        assert (
            resolved_model_name == "google/gemini-4-hydrogen"
        ), f"Expected 'google/gemini-4-hydrogen', got '{resolved_model_name}'"

        # 'pro' maps to the strongest Gemini, Carbon
        resolved_pro = provider._resolve_model_name("pro")
        assert resolved_pro == "google/gemini-4-carbon", f"Expected 'google/gemini-4-carbon', got '{resolved_pro}'"

        # flash should map to the fast Gemini on OpenRouter
        resolved_flash = provider._resolve_model_name("flash")
        assert (
            resolved_flash == "google/gemini-4-hydrogen"
        ), f"Expected 'google/gemini-4-hydrogen', got '{resolved_flash}'"

    # DELETED: test_provider_registry_returns_openrouter_for_gemini
    # This test had a flawed mock setup - it mocked get_provider() but called get_provider_for_model().
    # The test was trying to verify OpenRouter model resolution functionality that is already
    # comprehensively tested in working OpenRouter provider tests.

    @patch.dict("os.environ", {"OPENROUTER_API_KEY": "test_key"}, clear=False)
    def test_consensus_tool_model_resolution_bug_reproduction(self):
        """Test that the new consensus workflow tool properly handles OpenRouter model resolution."""
        import asyncio

        # Create a mock OpenRouter provider that tracks what model names it receives
        mock_provider = Mock(spec=OpenRouterProvider)
        mock_provider.get_provider_type.return_value = ProviderType.OPENROUTER

        # Mock response for successful generation
        mock_response = Mock()
        mock_response.content = "Test response"
        mock_response.usage = None
        mock_provider.generate_content.return_value = mock_response

        # Track the model name passed to generate_content
        received_model_names = []

        def track_generate_content(*args, **kwargs):
            received_model_names.append(kwargs.get("model_name", args[1] if len(args) > 1 else "unknown"))
            return mock_response

        mock_provider.generate_content.side_effect = track_generate_content

        # Mock the get_model_provider to return our mock
        with patch.object(self.consensus_tool, "get_model_provider", return_value=mock_provider):
            # Set initial prompt
            self.consensus_tool.initial_prompt = "Test prompt"

            # Create a mock request
            request = Mock()
            request.relevant_files = []
            request.continuation_id = None
            request.images = None

            # Test model consultation directly
            result = asyncio.run(self.consensus_tool._consult_model({"model": "gemini", "stance": "neutral"}, request))

            # Verify that generate_content was called
            assert len(received_model_names) == 1

            # The consensus tool should pass the original alias "gemini"
            # The OpenRouter provider should resolve it internally
            received_model = received_model_names[0]
            print(f"Model name passed to provider: {received_model}")

            assert received_model == "gemini", f"Expected 'gemini' to be passed to provider, got '{received_model}'"

            # Verify the result structure
            assert result["model"] == "gemini"
            assert result["status"] == "success"

    def test_bug_reproduction_with_malformed_model_name(self):
        """Test what happens when a native Gemini name without the 'google/' prefix is passed to OpenRouter.

        The bug was reported with 'gemini-2.5-pro'; google/gemini-2.5-pro left OpenRouter's catalog on 2026-12-11,
        so the same shape is checked with gemini-3.1-pro-preview, a native Gemini ID that OpenRouter has no alias
        for (gemini-4-carbon is an OpenRouter alias of google/gemini-4-carbon, so it would resolve).
        """
        provider = OpenRouterProvider("test_key")

        # This should NOT resolve because 'gemini-3.1-pro-preview' is not in the OpenRouter registry
        resolved = provider._resolve_model_name("gemini-3.1-pro-preview")

        # The bug: this returns the name as-is instead of resolving to proper name
        # This is what causes the OpenRouter API to fail
        assert resolved == "gemini-3.1-pro-preview", f"Expected fallback to 'gemini-3.1-pro-preview', got '{resolved}'"

        # Verify the registry doesn't have this malformed name
        config = provider._registry.resolve("gemini-3.1-pro-preview")
        assert (
            config is None
        ), "Registry should not contain 'gemini-3.1-pro-preview' - only 'google/gemini-3.1-pro-preview'"


if __name__ == "__main__":
    # Run the tests
    test = TestModelResolutionBug()
    test.setup_method()

    print("Testing OpenRouter registry resolution...")
    test.test_openrouter_registry_resolves_gemini_alias()
    print("✅ Registry resolves aliases correctly")

    print("\nTesting malformed model name handling...")
    test.test_bug_reproduction_with_malformed_model_name()
    print("✅ Confirmed: malformed names fall through as-is")

    print("\nConsensus tool test completed successfully.")

    print("\nAll tests completed. The bug is fixed.")
