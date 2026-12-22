"""zen's thinking_mode reaches Claude as effort, and a refusal or an answerless response is an error, not an empty answer."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from providers.anthropic import AnthropicNoAnswerError, AnthropicProvider
from providers.gemini import GeminiModelProvider
from providers.openrouter import OpenRouterProvider
from providers.shared import ModelResponse, ProviderType
from providers.shared.model_capabilities import THINKING_MODE_LEVELS
from tools.consensus import ConsensusTool


@pytest.fixture(autouse=True)
def _no_leftover_allow_list(monkeypatch):
    """Drop a restriction service an earlier test cached from its own *_ALLOWED_MODELS."""
    monkeypatch.setattr("utils.model_restrictions._restriction_service", None)


def _generate(model_name: str, text: str = "ok", stop_reason: str = "end_turn", stop_details=None, **kwargs):
    """(response, the parameters sent) of one native call answered with ``text`` and ``stop_reason``."""
    stream = MagicMock()
    # The shape of a live stream: stop_details arrives on the message_delta event only
    stream.__iter__.return_value = [
        *([SimpleNamespace(type="text", text=text)] if text else []),
        SimpleNamespace(
            type="message_delta", delta=SimpleNamespace(stop_reason=stop_reason, stop_details=stop_details)
        ),
    ]
    stream.get_final_message.return_value = SimpleNamespace(
        usage=SimpleNamespace(input_tokens=1, output_tokens=1), stop_reason=stop_reason
    )
    client = MagicMock()
    client.messages.stream.return_value.__enter__.return_value = stream
    client.messages.stream.return_value.__exit__.return_value = False
    provider = AnthropicProvider(api_key="test-key")
    provider._client = client
    response = provider.generate_content(prompt="hi", model_name=model_name, **kwargs)
    return response, client.messages.stream.call_args.kwargs


@pytest.mark.parametrize(
    "model,mode,effort",
    [
        ("opus", "minimal", "low"),
        ("opus", "medium", "medium"),
        ("sonnet", "high", "high"),
        ("claude-opus-5-6", "max", "xhigh"),
        ("claude-opus-4-6", "max", "high"),  # no xhigh before Opus 4.7
        ("claude-opus-4-5", "high", "high"),
    ],
)
def test_thinking_mode_is_sent_as_effort(model, mode, effort):
    _, sent = _generate(model, thinking_mode=mode)
    assert sent["extra_body"]["output_config"] == {"effort": effort}


@pytest.mark.parametrize("model,adaptive", [("opus", True), ("claude-opus-4-8", True), ("claude-opus-4-6", False)])
def test_adaptive_thinking_is_switched_on_except_beside_a_temperature(model, adaptive):
    # Opus 4.7 and 4.8 answer without thinking unless asked (live, 2026-12-22)
    _, sent = _generate(model, thinking_mode="high")
    assert (sent["extra_body"].get("thinking") == {"type": "adaptive"}) == adaptive
    assert ("temperature" in sent) != adaptive


@pytest.mark.parametrize("model,mode", [("claude-haiku-4-5", "high"), ("opus", None)])
def test_no_effort_for_a_model_that_rejects_it_or_without_a_mode(model, mode):
    _, sent = _generate(model, thinking_mode=mode)
    assert "extra_body" not in sent


def test_every_claude_that_takes_effort_states_its_own_default():
    for name, caps in AnthropicProvider(api_key="test-key").get_all_model_capabilities().items():
        assert bool(caps.thinking_levels) == bool(caps.default_reasoning_effort), name


def test_the_superseded_models_keep_their_versioned_names():
    claude, gemini = AnthropicProvider(api_key="test-key"), GeminiModelProvider(api_key="test-key")
    router = OpenRouterProvider(api_key="test-key")
    assert claude._resolve_model_name("opus-5.5") == "claude-opus-5-5"
    assert claude._resolve_model_name("sonnet-5.5") == "claude-sonnet-5-5"
    assert gemini._resolve_model_name("hydrogen") == "gemini-4-hydrogen"
    assert router._resolve_model_name("opus-5.5") == "anthropic/claude-opus-5.5"
    assert router._resolve_model_name("sonnet-5.5") == "anthropic/claude-sonnet-5.5"
    assert router._resolve_model_name("hydrogen") == "google/gemini-4-hydrogen"


def test_catalog_default_efforts_are_thinking_modes():
    # default_thinking_mode ignores a default it does not know, which would let a tool's medium lower the model
    for provider in (AnthropicProvider(api_key="test-key"), OpenRouterProvider(api_key="test-key")):
        for name, caps in provider.get_all_model_capabilities().items():
            if caps.thinking_levels and caps.default_reasoning_effort:
                assert caps.default_reasoning_effort in THINKING_MODE_LEVELS, name


def test_an_unset_mode_never_goes_below_the_models_own_default():
    claude = AnthropicProvider(api_key="test-key")
    assert claude.get_capabilities("fable").default_thinking_mode("medium") == "high"
    assert claude.get_capabilities("opus").default_thinking_mode("medium") == "medium"
    assert claude.get_capabilities("opus").default_thinking_mode("high") == "high"
    assert claude.get_capabilities("fable").default_thinking_mode("max") == "max"
    # No stated default: the tool's own
    assert claude.get_capabilities("claude-haiku-4-5").default_thinking_mode("medium") == "medium"
    assert GeminiModelProvider(api_key="test-key").get_capabilities("flash").default_thinking_mode("medium") == "medium"


@pytest.mark.parametrize(
    "model,mode,effort",
    [
        ("opus", "high", "high"),
        ("opus", "max", "xhigh"),
        ("opus", None, "medium"),
        ("fable", None, "high"),
        ("flash", "high", "medium"),  # Helium, held to levels that fit one OpenRouter request
        ("flash", "minimal", "minimal"),
    ],
)
def test_openrouter_sends_the_same_effort(model, mode, effort):
    provider = OpenRouterProvider(api_key="test-key")
    options = provider._chat_request_options(provider.get_capabilities(model), mode)
    assert options == {"extra_body": {"reasoning": {"effort": effort}}}


@pytest.mark.parametrize(
    "details",
    [SimpleNamespace(category="cyber", explanation="Looks like exploit work."), {"category": "cyber"}, None],
)
@pytest.mark.parametrize("partial", ["", "Here is the first"])
def test_a_refusal_is_an_error_that_names_the_category(details, partial):
    with pytest.raises(AnthropicNoAnswerError) as exc:
        _generate("opus", text=partial, stop_reason="refusal", stop_details=details)
    message = str(exc.value)
    assert "claude-opus-5-6 declined this request" in message
    assert ("cyber" in message) == (details is not None)
    assert "did not switch models" in message
    assert "Here is the first" not in message


def test_running_out_of_tokens_before_answering_is_an_error():
    with pytest.raises(AnthropicNoAnswerError, match="128,000 output tokens .* lower thinking_mode"):
        _generate("sonnet", text="", stop_reason="max_tokens")


def test_a_cut_off_answer_is_kept_with_its_finish_reason():
    response, _ = _generate("sonnet", text="partial", stop_reason="max_tokens")
    assert response.content == "partial"
    assert response.metadata["finish_reason"] == "max_tokens"


@pytest.mark.asyncio
async def test_an_empty_consensus_answer_is_a_failed_consultation():
    empty = ModelResponse(
        content="",
        usage={},
        model_name="flash",
        friendly_name="Gemini",
        provider=ProviderType.GOOGLE,
        metadata={"finish_reason": "SAFETY"},
    )
    tool = ConsensusTool()
    tool.original_proposal = "Should we?"
    request = SimpleNamespace(relevant_files=[], images=None, continuation_id=None)
    with patch.object(GeminiModelProvider, "generate_content", return_value=empty) as call:
        result = await tool._consult_model({"model": "flash"}, request)
    call.assert_called_once()
    assert result["status"] == "error"
    assert "SAFETY" in result["error"]


@pytest.mark.parametrize(
    "command,tool",
    [
        (["chat", "hi"], "tools.chat.ChatTool"),
        (["debug", "it broke"], "tools.debug.DebugIssueTool"),
        (["codereview", "-f", "a.py"], "tools.codereview.CodeReviewTool"),
        (["thinkdeep", "why"], "tools.thinkdeep.ThinkDeepTool"),
    ],
)
def test_the_cli_passes_the_thinking_mode_on(command, tool):
    from zen_cli.main import cli

    execute = AsyncMock(return_value=[SimpleNamespace(text=json.dumps({"status": "ok"}))])
    with patch(f"{tool}.execute", execute):
        result = CliRunner().invoke(cli, [*command, "--thinking-mode", "max", "--json"])
    assert result.exit_code == 0, result.output
    assert execute.call_args.args[0]["thinking_mode"] == "max"


@pytest.mark.parametrize("command", [["chat", "hi"], ["debug", "it broke"], ["codereview"]])
def test_the_thinking_mode_reaches_the_provider_call(command, tmp_path):
    from zen_cli.main import cli

    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    answer = ModelResponse(
        content="fine", usage={}, model_name="flash", friendly_name="Gemini", provider=ProviderType.GOOGLE, metadata={}
    )
    with patch.object(GeminiModelProvider, "generate_content", return_value=answer) as call:
        result = CliRunner().invoke(
            cli, [*command, "-f", str(source), "--model", "flash", "--thinking-mode", "low", "--json"]
        )
    assert result.exit_code == 0, result.output
    assert call.call_args.kwargs["thinking_mode"] == "low"


def test_a_continued_workflow_keeps_its_thinking_mode():
    from utils.workflow_session import build_continuation_arguments

    state = {"step_number": 1, "total_steps": 3, "last_arguments": {"thinking_mode": "low"}}
    assert build_continuation_arguments(state, "found it")["thinking_mode"] == "low"
    assert "thinking_mode" not in build_continuation_arguments({**state, "last_arguments": {}}, "found it")
