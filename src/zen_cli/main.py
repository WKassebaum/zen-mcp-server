#!/usr/bin/env python3
"""
Zen CLI - Standalone command-line interface for Zen MCP Server

Provides direct access to all Zen AI tools without requiring an MCP server.
Compatible with Claude Code, CI/CD pipelines, and interactive terminal use.

Architecture:
- Uses root providers/ (catalog-based, from main v8.0.0)
- Uses root tools/ (MCP tools, adapted for CLI)
- Adds CLI-specific features in src/zen_cli/utils/
"""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

# Load environment variables from ~/.zen/.env
zen_config_dir = Path.home() / ".zen"
env_file = zen_config_dir / ".env"


def _user_env_opted_out() -> bool:
    """True when ZEN_NO_USER_ENV is 1, true or yes (any case): skip loading ~/.zen/.env.

    The unit tests set it (tests/conftest.py) so a developer's real keys and settings never reach them.
    """
    return os.environ.get("ZEN_NO_USER_ENV", "").strip().lower() in ("1", "true", "yes")


# CRITICAL: Load CLI env vars BEFORE any imports that use get_env()
# Must update both os.environ (for os.getenv) and utils.env's _DOTENV_VALUES (for override mode)
if env_file.exists() and not _user_env_opted_out():
    from dotenv import dotenv_values

    cli_env_values = dotenv_values(env_file)

    # 1. Set in os.environ so os.getenv() finds them
    for key, value in cli_env_values.items():
        if value is not None:
            os.environ[key] = value

    # 2. Update utils.env's _DOTENV_VALUES for override mode
    from utils.env import reload_env

    reload_env(cli_env_values)

# NOW safe to import modules that use get_env() - they'll see CLI's .env values
from config import __version__
from providers.anthropic import AnthropicProvider
from providers.azure_openai import AzureOpenAIProvider
from providers.custom import CustomProvider
from providers.dial import DIALModelProvider

# Import providers from root
from providers.gemini import GeminiModelProvider
from providers.openai import OpenAIModelProvider
from providers.openrouter import OpenRouterProvider
from providers.registry import ModelProviderRegistry
from providers.shared import ProviderType
from providers.xai import XAIModelProvider

# Import tools from root (import individually in commands to avoid name conflicts)
# from tools import chat, debug, codereview, consensus, analyze, planner, thinkdeep
# from tools import challenge, precommit, refactor, secaudit, testgen, docgen
# Import utilities (get_env imported via reload_env above)
from utils.env import get_env

console = Console()
logger = logging.getLogger(__name__)


def _jsonable(obj):
    """Best-effort conversion of a non-TextContent tool item to a serializable value."""
    for attr in ("model_dump", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    return str(obj)


def _parse_tool_result(result):
    """Normalize a tool execute() result into a plain Python value.

    Tools return list[TextContent] whose first item's ``.text`` is normally a
    JSON string (ToolOutput). Falls back gracefully for empty, multi-item,
    non-JSON, or already-parsed results.
    """
    if not isinstance(result, list):
        return result
    if not result:
        return []
    items = []
    for item in result:
        text = getattr(item, "text", None)
        if text is None:
            items.append(_jsonable(item))
            continue
        try:
            items.append(json.loads(text))
        except (json.JSONDecodeError, TypeError):
            items.append({"content": text})
    return items[0] if len(items) == 1 else items


def print_result_json(result):
    """Serialize a tool result to JSON for --json output.

    Tools return a list[TextContent] whose first item's ``.text`` is normally a
    JSON string. Mirror the consensus/workflow handling (json.loads(result[0].text))
    and degrade safely for empty, multi-item, or non-JSON results so --json never
    crashes with "Object of type TextContent is not JSON serializable".
    """
    console.print_json(data=_parse_tool_result(result))


def _media_notices(parsed) -> list[str]:
    """``media_notice`` lines in a tool result: its metadata, a workflow's expert analysis, a consensus model's reply."""
    if not isinstance(parsed, dict):
        return []
    notices: list[str] = []
    for block in (parsed, parsed.get("expert_analysis"), parsed.get("model_response")):
        metadata = block.get("metadata") if isinstance(block, dict) else None
        notice = metadata.get("media_notice") if isinstance(metadata, dict) else None
        if isinstance(notice, str) and notice and notice not in notices:
            notices.append(notice)
    return notices


def print_media_notices(parsed) -> None:
    """Print a result's media notices (uploads, xAI search calls) dimmed, as plain text: names may hold markup."""
    for notice in _media_notices(parsed):
        console.print(Text(notice, style="dim"))


def print_result_human(result):
    """Pretty-print a tool result for human terminal output.

    Prefer the ToolOutput ``content`` field as Markdown when present; otherwise
    print the parsed payload or raw value. Matches the clink/challenge/apilookup
    human path and fixes chat/debug/codereview which previously only handled
    bare dicts (never list[TextContent]).
    """
    parsed = _parse_tool_result(result)
    if isinstance(parsed, dict):
        body = parsed.get("content", parsed)
        if isinstance(body, str):
            console.print(Markdown(body))
        else:
            console.print_json(data=body if body is not parsed else parsed)
        print_media_notices(parsed)
        return
    if isinstance(parsed, str):
        console.print(Markdown(parsed))
        return
    if parsed == []:
        console.print("[dim](no content)[/dim]")
        return
    console.print(parsed)


class ZenCLI:
    """Main CLI orchestrator that bridges CLI commands to MCP tools."""

    def __init__(self, verbose: bool = False):
        """Initialize CLI with provider registry."""
        self.verbose = verbose
        self.registry = ModelProviderRegistry()
        self._initialize_providers()

    def _initialize_providers(self):
        """Register all available providers based on API keys (from server.py pattern)."""
        registered = []

        # Gemini provider
        if get_env("GEMINI_API_KEY"):
            ModelProviderRegistry.register_provider(ProviderType.GOOGLE, GeminiModelProvider)
            registered.append("Gemini")

        # OpenAI provider
        if get_env("OPENAI_API_KEY"):
            ModelProviderRegistry.register_provider(ProviderType.OPENAI, OpenAIModelProvider)
            registered.append("OpenAI")

        # Anthropic provider
        if get_env("ANTHROPIC_API_KEY"):
            ModelProviderRegistry.register_provider(ProviderType.ANTHROPIC, AnthropicProvider)
            registered.append("Anthropic")

        # Azure OpenAI provider
        if get_env("AZURE_OPENAI_KEY") and get_env("AZURE_OPENAI_ENDPOINT"):
            ModelProviderRegistry.register_provider(ProviderType.AZURE, AzureOpenAIProvider)
            registered.append("Azure")

        # X.AI provider
        if get_env("XAI_API_KEY"):
            ModelProviderRegistry.register_provider(ProviderType.XAI, XAIModelProvider)
            registered.append("X.AI")

        # DIAL provider
        if get_env("DIAL_API_KEY") and get_env("DIAL_API_URL"):
            ModelProviderRegistry.register_provider(ProviderType.DIAL, DIALModelProvider)
            registered.append("DIAL")

        # Custom provider (Ollama, etc.)
        custom_url = get_env("CUSTOM_API_URL")
        if custom_url:
            # Use factory pattern for custom provider
            def custom_provider_factory(api_key: str):
                return CustomProvider(api_key=api_key or "", base_url=custom_url)

            ModelProviderRegistry.register_provider(ProviderType.CUSTOM, custom_provider_factory)
            registered.append("Custom")

        # OpenRouter provider (always enabled as fallback)
        if get_env("OPENROUTER_API_KEY"):
            ModelProviderRegistry.register_provider(ProviderType.OPENROUTER, OpenRouterProvider)
            registered.append("OpenRouter")

        if self.verbose:
            if registered:
                console.print(f"[green]✓ Providers registered:[/green] {', '.join(registered)}")
            else:
                console.print("[yellow]⚠ No providers configured. Set API keys for at least one provider.[/yellow]")

        return registered


def _present_workflow_step(result: dict, session_id: str, tool_name: str):
    """
    Present workflow step results with clear continuation guidance.

    Args:
        result: Enhanced workflow result with continuation instructions
        session_id: Session identifier
        tool_name: Name of the workflow tool
    """
    # Header with session info
    console.print(f"\n[bold cyan]{'='*70}[/bold cyan]")
    console.print(f"[bold]Workflow Session:[/bold] [yellow]{session_id}[/yellow]")
    console.print(f"[bold]Tool:[/bold] {tool_name}")
    console.print(f"[bold]Step:[/bold] {result.get('step_number', '?')}/{result.get('total_steps', '?')}")
    console.print(f"[bold cyan]{'='*70}[/bold cyan]\n")

    # Main content
    if "content" in result and result["content"]:
        console.print(Markdown(result["content"]))
    elif "step" in result:
        console.print(Markdown(result["step"]))
    print_media_notices(result)

    # Workflow status and continuation
    if result.get("workflow_status") == "in_progress":
        console.print("\n[bold yellow]⚠️  Workflow Continuation Required[/bold yellow]\n")

        # Show continuation command
        if "continuation_command" in result:
            console.print("[dim]To continue this workflow, run:[/dim]")
            console.print(f"[green]{result['continuation_command']}[/green]\n")

        # Show manual user instructions
        if "workflow_instructions" in result and "for_manual_users" in result["workflow_instructions"]:
            console.print("[dim]" + result["workflow_instructions"]["for_manual_users"] + "[/dim]")

    elif result.get("workflow_status") == "complete":
        console.print("\n[bold green]✓ Workflow Complete![/bold green]")
        console.print("[dim]Session has been automatically cleaned up.[/dim]")


# Global context object for Click
@click.group()
@click.version_option(version=__version__, prog_name="zen")
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose output")
@click.pass_context
def cli(ctx, verbose):
    """Zen CLI - AI-powered development assistant

    Provides direct access to multi-model AI orchestration for code analysis,
    debugging, reviews, and more. Compatible with Claude Code and terminal use.

    Examples:
        zen chat "Explain REST APIs"
        zen debug "OAuth not working" --files auth.py
        zen codereview --files src/*.py --type security
        zen consensus "Microservices vs monolith?" --models gemini-pro,gpt-6.3-astra
    """
    # Create ZenCLI instance and store in context
    ctx.ensure_object(dict)
    ctx.obj["zen"] = ZenCLI(verbose=verbose)


def _get_zen_instance(ctx: click.Context) -> ZenCLI:
    """Helper to get ZenCLI instance from context."""
    if ctx.obj is None:
        ctx.obj = {}
    if "zen" not in ctx.obj:
        ctx.obj["zen"] = ZenCLI(verbose=False)
    return ctx.obj["zen"]


# Reasoning depth for one call. Claude gets it as effort and Gemini as a thinking level or budget; OpenAI and Grok
# models ignore it (docs/plans/BACKLOG.md).
thinking_mode_option = click.option(
    "--thinking-mode",
    type=click.Choice(["minimal", "low", "medium", "high", "max"]),
    help="Reasoning depth for Claude and Gemini models (default: the tool's or model's own)",
)


@cli.command()
@click.argument("message")
@click.option("--model", default="auto", help="Model to use (default: auto)")
@thinking_mode_option
@click.option("--files", "-f", multiple=True, help="Context files to include")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def chat(ctx, message, model, thinking_mode, files, output_json):
    """Chat with AI for brainstorming and quick consultations

    Examples:
        zen chat "Explain REST APIs"
        zen chat "Best practices for error handling" --model gemini-pro
        zen chat "Analyze this code" --files app.py
    """
    _get_zen_instance(ctx)

    # Prepare arguments for chat tool
    arguments = {
        "prompt": message,
        "model": model,
        "working_directory_absolute_path": os.getcwd(),
    }

    # Add files if provided. The field is absolute_file_paths on ChatRequest;
    # sending "files" here is silently discarded by pydantic (see d2773f4).
    if files:
        arguments["absolute_file_paths"] = [os.path.abspath(f) for f in files]
    if thinking_mode:
        arguments["thinking_mode"] = thinking_mode

    # Execute chat tool asynchronously
    try:
        from tools.chat import ChatTool

        result = asyncio.run(ChatTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command()
@click.argument("problem")
@click.option("--files", "-f", multiple=True, help="Files to analyze")
@click.option(
    "--confidence",
    type=click.Choice(["exploring", "low", "medium", "high", "certain"]),
    default="exploring",
    help="Initial confidence level",
)
@click.option("--model", default="auto", help="Model to use")
@thinking_mode_option
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def debug(ctx, problem, files, confidence, model, thinking_mode, output_json):
    """Debug issues with systematic investigation

    Examples:
        zen debug "OAuth tokens not persisting" --files auth.py session.py
        zen debug "Memory leak after 1000 requests" --confidence medium
    """
    _get_zen_instance(ctx)

    # DebugIssueTool is a workflow tool: it requires the step protocol. A CLI
    # invocation is inherently one-shot, so present it as a single completed
    # step (next_step_required=False) which routes straight to expert analysis
    # rather than returning next-step guidance the CLI cannot act on.
    arguments = {
        "step": problem,
        "step_number": 1,
        "total_steps": 1,
        "next_step_required": False,
        "findings": problem,
        "confidence": confidence,
        "model": model,
        "relevant_files": [os.path.abspath(f) for f in files] if files else [],
        "files_checked": [os.path.abspath(f) for f in files] if files else [],
    }
    if thinking_mode:
        arguments["thinking_mode"] = thinking_mode

    try:
        from tools.debug import DebugIssueTool

        result = asyncio.run(DebugIssueTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command()
@click.option("--files", "-f", multiple=True, help="Files to review")
@click.option(
    "--type",
    "review_type",
    type=click.Choice(["full", "security", "performance", "quick"]),
    default="full",
    help="Type of review",
)
@click.option("--model", default="auto", help="Model to use")
@thinking_mode_option
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def codereview(ctx, files, review_type, model, thinking_mode, output_json):
    """Professional code review with severity levels

    Examples:
        zen codereview --files src/*.py --type security
        zen codereview --files auth/ payment/ --type all
    """
    _get_zen_instance(ctx)

    if not files:
        console.print("[yellow]Warning:[/yellow] No files specified. Use --files to specify files to review.")
        return

    # Workflow tool: see the note on debug above for why this is one step.
    abs_files = [os.path.abspath(f) for f in files]
    arguments = {
        "step": f"Perform a {review_type} code review of: {', '.join(files)}",
        "step_number": 1,
        "total_steps": 1,
        "next_step_required": False,
        "findings": "Initial review request from CLI",
        "relevant_files": abs_files,
        "files_checked": abs_files,
        "review_type": review_type,
        "model": model,
    }
    if thinking_mode:
        arguments["thinking_mode"] = thinking_mode

    try:
        from tools.codereview import CodeReviewTool

        result = asyncio.run(CodeReviewTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


async def _run_consensus(arguments: dict) -> list:
    """Run every consensus step: step 1 consults the first model, each later step the next one.

    One ConsensusTool instance runs them all, since it keeps the expanded roster between steps. Returns each
    step's parsed result, stopping at consensus_complete (or at a result that is not a step).
    """
    from tools.consensus import ConsensusTool

    tool = ConsensusTool()
    # Each step's model reads the files of that step's request, so every step carries step 1's
    shared = {key: arguments[key] for key in ("relevant_files", "images") if arguments.get(key)}
    steps: list = []
    while True:
        data = _parse_tool_result(await tool.execute(arguments))
        steps.append(data)
        if not isinstance(data, dict) or data.get("consensus_complete") or "step_number" not in data:
            return steps
        total_steps = data.get("total_steps", 0)
        if data["step_number"] >= total_steps:  # no model left to consult: never loop past the roster
            return steps
        step_number = data["step_number"] + 1
        offer = data.get("continuation_offer") or {}
        consulted = data.get("model_consulted", "the model")
        arguments = {
            "step": f"Recorded {consulted}'s response.",
            "step_number": step_number,
            "total_steps": total_steps,
            "next_step_required": step_number < total_steps,
            "findings": f"{consulted} gave its {data.get('model_stance', 'neutral')} verdict.",
            "continuation_id": offer.get("continuation_id") or arguments.get("continuation_id"),
            "current_model_index": data.get("current_model_index", step_number - 1),
            **shared,
        }


@cli.command()
@click.argument("question")
@click.option(
    "--models",
    "-m",
    multiple=True,
    help="Models to consult (e.g., gemini-pro,gpt-6.3-astra). Default: frontier, the top model of each configured provider",
)
@click.option("--json", "output_json", is_flag=True, help="Output every step's result as a JSON list")
@click.pass_context
def consensus(ctx, question, models, output_json):
    """Get consensus from multiple AI models

    Examples:
        zen consensus "Should we use microservices or monolith?"
        zen consensus "PostgreSQL vs MongoDB?" --models gemini-pro,gpt-6.3-astra,gpt-4
    """
    _get_zen_instance(ctx)

    # Parse models if provided
    model_list = []
    if models:
        for model_str in models:
            # Handle comma-separated models in single argument
            model_list.extend(m.strip() for m in model_str.split(",") if m.strip())

    # No models: 'frontier', which the tool expands into the top model of each configured provider
    if not model_list:
        model_list = ["frontier"]

    # Build workflow arguments matching ConsensusRequest schema. The tool sets total_steps from the expanded roster.
    arguments = {
        "step": question,  # The proposal/question for models to evaluate
        "step_number": 1,
        "total_steps": len(model_list),  # One step per model
        "next_step_required": True,
        "findings": "Initializing consensus workflow",
        "models": [{"model": m, "stance": "neutral"} for m in model_list],
        "relevant_files": [],
        "current_model_index": 0,
        "model_responses": [],
    }

    try:
        steps = asyncio.run(_run_consensus(arguments))

        if output_json:
            console.print_json(data=steps)
        else:
            for result_data in steps:
                if not isinstance(result_data, dict):
                    console.print(result_data)
                    continue

                # Display each model consultation
                if "model_response" in result_data:
                    model_resp = result_data["model_response"]
                    console.print(f"\n[bold cyan]Model:[/bold cyan] {model_resp.get('model', 'unknown')}")
                    console.print(f"[bold cyan]Stance:[/bold cyan] {model_resp.get('stance', 'neutral')}\n")
                    if model_resp.get("status") == "error":
                        console.print(f"[red]Error:[/red] {model_resp.get('error', 'unknown error')}")
                    else:
                        console.print(Markdown(model_resp.get("verdict", "")))
                print_media_notices(result_data)

                # Display synthesis if complete
                if result_data.get("consensus_complete"):
                    console.print("\n[bold green]Consensus Complete![/bold green]")
                    console.print("\n" + result_data.get("next_steps", ""))

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command("listmodels")
@click.option(
    "--format", "output_format", type=click.Choice(["table", "json", "simple"]), default="table", help="Output format"
)
@click.pass_context
def listmodels_cmd(ctx, output_format):
    """List all available AI models

    Examples:
        zen listmodels              # Table format (default)
        zen listmodels --format json  # JSON format for scripts
        zen listmodels --format simple # Simple text list
    """
    zen = _get_zen_instance(ctx)

    try:
        if output_format == "json":
            # For JSON, return structured data from registry
            providers_data = []
            for provider_type in zen.registry.get_available_providers():
                provider = zen.registry.get_provider(provider_type)
                if provider:
                    models = zen.registry.get_available_model_names(provider_type)
                    providers_data.append(
                        {
                            "provider": provider_type.value if hasattr(provider_type, "value") else str(provider_type),
                            "models": sorted(models),
                            "count": len(models),
                        }
                    )
            console.print_json(data={"providers": providers_data})
        elif output_format == "simple":
            # Simple text-only format - exhaustive list for easy selection
            console.print("\n[bold]Available AI Models[/bold]\n")

            total_models = 0
            for provider_type in zen.registry.get_available_providers():
                provider = zen.registry.get_provider(provider_type)
                if not provider:
                    continue

                models = zen.registry.get_available_model_names(provider_type)
                if models:
                    provider_name = provider_type.value if hasattr(provider_type, "value") else str(provider_type)
                    console.print(f"[cyan]{provider_name}[/cyan]: {len(models)} models")
                    # Show ALL models for easy selection
                    for model in sorted(models):
                        console.print(f"  • {model}")
                    console.print()
                    total_models += len(models)

            console.print(f"[bold]Total: {total_models} models[/bold]\n")
        else:  # table format
            # Table format - use Rich table
            table = Table(title="Available AI Models", show_header=True, header_style="bold magenta")
            table.add_column("Provider", style="cyan", no_wrap=True)
            table.add_column("Status", style="green", no_wrap=True)
            table.add_column("Models", style="yellow")
            table.add_column("Count", justify="right", style="blue")

            total_models = 0
            for provider_type in zen.registry.get_available_providers():
                provider = zen.registry.get_provider(provider_type)
                provider_name = provider_type.value if hasattr(provider_type, "value") else str(provider_type)

                if provider:
                    models = zen.registry.get_available_model_names(provider_type)
                    model_count = len(models)
                    total_models += model_count

                    if model_count > 0:
                        status = "✅ Configured"
                        sample_models = sorted(models)[:3]
                        model_display = ", ".join(sample_models)
                        if len(models) > 3:
                            model_display += f", +{len(models) - 3} more"
                    else:
                        status = "❌ No models"
                        model_display = "-"

                    table.add_row(provider_name, status, model_display, str(model_count))

            table.add_section()
            table.add_row("[bold]Total[/bold]", "", "", f"[bold]{total_models}[/bold]")

            console.print(table)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command()
@click.pass_context
def version(ctx):
    """Show version information"""
    console.print(f"Zen CLI v{__version__}")
    console.print("Based on Zen MCP Server v9.0.0")


def _setup_mcp_registration(console, config: dict):
    """Detect, verify, and update MCP registration with Claude Code."""
    import json
    import shutil

    console.print("\n[bold cyan]═══ MCP Registration ═══[/bold cyan]")
    console.print("[dim]Checking Claude Code MCP server registration[/dim]\n")

    # 1. Check if claude CLI is available
    claude_cmd = shutil.which("claude")
    if not claude_cmd:
        console.print("  [yellow]⚠[/yellow] Claude Code CLI not found in PATH")
        console.print("  [dim]Install Claude Code to enable MCP integration[/dim]")
        console.print("  [dim]Manual registration: claude mcp add zen -s user -- zen-mcp-server[/dim]")
        return

    # 2. Check if zen-mcp-server binary is available
    zen_server_cmd = shutil.which("zen-mcp-server")
    if not zen_server_cmd:
        console.print("  [yellow]⚠[/yellow] zen-mcp-server not found in PATH")
        console.print("  [dim]Run: pip install -e . (from the zen-mcp-server repo)[/dim]")
        return

    # 3. Read current MCP configuration
    current_config = None
    update_reason = None

    # Check user-scope settings (~/.config/claude-code/settings.json)
    settings_path = Path.home() / ".config" / "claude-code" / "settings.json"
    if settings_path.exists():
        try:
            with open(settings_path) as f:
                settings = json.load(f)
            current_config = settings.get("mcpServers", {}).get("zen")
        except (json.JSONDecodeError, OSError):
            pass

    # 4. Verify current registration
    if current_config:
        cmd = current_config.get("command", "")
        args = current_config.get("args", [])

        if cmd == "docker":
            update_reason = "currently points to Docker (stale)"
        elif cmd == "zen-mcp-server" and not args:
            # Correct configuration — verify binary still exists at expected path
            console.print(f"  [green]✓[/green] MCP registered: [cyan]{cmd}[/cyan]")
            console.print(f"  [green]✓[/green] Binary found: [dim]{zen_server_cmd}[/dim]")
            return
        elif cmd and Path(cmd).name == "zen-mcp-server":
            # Points to a specific path — verify it exists
            if Path(cmd).exists():
                console.print(f"  [green]✓[/green] MCP registered: [cyan]{cmd}[/cyan]")
                return
            else:
                update_reason = f"binary not found at {cmd}"
        elif cmd == "python" or cmd.endswith("/python") or cmd.endswith("/python3"):
            # Old-style registration via python server.py — check if server.py path is valid
            server_path = args[-1] if args else ""
            if server_path and Path(server_path).exists():
                console.print(f"  [green]✓[/green] MCP registered: [cyan]{cmd} {' '.join(args)}[/cyan]")
                console.print("  [dim]Tip: Can simplify to 'zen-mcp-server' (run zen setup again to update)[/dim]")
                return
            else:
                update_reason = f"server.py not found at {server_path}"
        else:
            update_reason = f"unexpected command: {cmd}"
    else:
        update_reason = "not registered"

    # 5. Register or update
    from rich.prompt import Confirm

    if current_config:
        console.print(f"  [yellow]⚠[/yellow] MCP registration needs update ({update_reason})")
    else:
        console.print("  [dim]Zen is not registered as an MCP server with Claude Code[/dim]")

    if Confirm.ask("  Register zen with Claude Code?", default=True):
        try:
            import subprocess

            # Build env args from configured API keys
            env_args = []
            env_key_map = {
                "GEMINI_API_KEY": "GEMINI_API_KEY",
                "OPENAI_API_KEY": "OPENAI_API_KEY",
                "ANTHROPIC_API_KEY": "ANTHROPIC_API_KEY",
                "XAI_API_KEY": "XAI_API_KEY",
                "OPENROUTER_API_KEY": "OPENROUTER_API_KEY",
            }
            for config_key, env_name in env_key_map.items():
                value = config.get(config_key, "")
                if value:
                    env_args.extend(["-e", f"{env_name}={value}"])

            # Remove existing registration first (ignore errors if not present)
            subprocess.run(
                [claude_cmd, "mcp", "remove", "zen", "-s", "user"],
                capture_output=True,
                timeout=15,
            )

            # Register with claude mcp add
            cmd_parts = [claude_cmd, "mcp", "add", "zen", "-s", "user"]
            cmd_parts.extend(env_args)
            cmd_parts.extend(["--", "zen-mcp-server"])

            result = subprocess.run(
                cmd_parts,
                capture_output=True,
                text=True,
                timeout=15,
            )

            if result.returncode == 0:
                console.print("  [green]✓[/green] Registered zen with Claude Code")
                console.print(f"  [dim]Binary: {zen_server_cmd}[/dim]")
            else:
                # Fallback: write directly to settings.json
                console.print(f"  [yellow]⚠[/yellow] claude mcp add returned: {result.stderr.strip()}")
                console.print("  [dim]Attempting direct config update...[/dim]")
                _write_mcp_config_directly(console, settings_path, env_args, config)

        except subprocess.TimeoutExpired:
            console.print("  [yellow]⚠[/yellow] claude mcp add timed out, writing config directly...")
            _write_mcp_config_directly(console, settings_path, [], config)
        except Exception as e:
            console.print(f"  [red]✗[/red] Registration failed: {e}")
            console.print("  [dim]Manual: claude mcp add zen -s user -- zen-mcp-server[/dim]")


def _write_mcp_config_directly(console, settings_path: Path, env_args: list, config: dict):
    """Fallback: write MCP config directly to settings.json."""
    import json

    try:
        settings = {}
        if settings_path.exists():
            with open(settings_path) as f:
                settings = json.load(f)

        if "mcpServers" not in settings:
            settings["mcpServers"] = {}

        zen_entry = {"command": "zen-mcp-server"}

        # Add env vars if any API keys configured
        env_vars = {}
        for key in ["GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY"]:
            value = config.get(key, "")
            if value:
                env_vars[key] = value

        if env_vars:
            zen_entry["env"] = env_vars

        settings["mcpServers"]["zen"] = zen_entry

        settings_path.parent.mkdir(parents=True, exist_ok=True)
        with open(settings_path, "w") as f:
            json.dump(settings, f, indent=2)
            f.write("\n")

        console.print("  [green]✓[/green] Updated MCP config directly")
        console.print(f"  [dim]{settings_path}[/dim]")
    except Exception as e:
        console.print(f"  [red]✗[/red] Direct config update failed: {e}")
        console.print("  [dim]Manual: claude mcp add zen -s user -- zen-mcp-server[/dim]")


@cli.command()
@click.pass_context
def setup(ctx):
    """Interactive setup wizard for Zen CLI configuration

    Guides you through configuring API keys, storage settings,
    and MCP registration with Claude Code.
    """

    from rich.panel import Panel
    from rich.prompt import Confirm, Prompt

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]Zen CLI Setup Wizard[/bold cyan]\n\n"
            "This wizard will help you configure Zen CLI.\n"
            "Press Enter to keep existing values, or type new values to update.",
            border_style="cyan",
        )
    )
    console.print()

    # Ensure config directory exists
    zen_config_dir.mkdir(exist_ok=True)

    # Load existing .env file if it exists
    existing_config = {}
    if env_file.exists():
        console.print("[dim]Found existing configuration at ~/.zen/.env[/dim]")
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    # Remove quotes if present
                    value = value.strip().strip('"').strip("'")
                    existing_config[key] = value
        console.print()
    else:
        console.print("[yellow]No existing configuration found. Creating new ~/.zen/.env[/yellow]")
        console.print()

    def mask_api_key(key: str) -> str:
        """Mask API key showing first 6 and last 6 characters"""
        if not key or len(key) < 20:
            return "****"
        return f"{key[:6]}...{key[-6:]}"

    def prompt_for_value(
        key: str, description: str, current_value: str = "", required: bool = False, is_secret: bool = False
    ) -> str:
        """Prompt user for a configuration value"""
        if current_value:
            if is_secret:
                display_value = mask_api_key(current_value)
                prompt_text = f"{description} [dim](current: {display_value})[/dim]"
            else:
                prompt_text = f"{description} [dim](current: {current_value})[/dim]"
        else:
            prompt_text = description
            if required:
                prompt_text += " [red](required)[/red]"

        # Rich prints the default after the prompt, which would show a saved secret in full beside its masked form
        value = Prompt.ask(prompt_text, default=current_value if current_value else "", show_default=not is_secret)
        return value.strip()

    # Configuration items to prompt for
    config = {}

    # API Keys Section
    console.print("[bold cyan]═══ API Keys ═══[/bold cyan]")
    console.print("[dim]Configure API keys for different AI providers[/dim]\n")

    config["GEMINI_API_KEY"] = prompt_for_value(
        "GEMINI_API_KEY",
        "Google Gemini API Key",
        existing_config.get("GEMINI_API_KEY", ""),
        required=True,
        is_secret=True,
    )

    config["OPENAI_API_KEY"] = prompt_for_value(
        "OPENAI_API_KEY", "OpenAI API Key", existing_config.get("OPENAI_API_KEY", ""), required=False, is_secret=True
    )

    if Confirm.ask("\nConfigure optional API keys? (Anthropic, XAI, OpenRouter)", default=False):
        console.print()
        config["ANTHROPIC_API_KEY"] = prompt_for_value(
            "ANTHROPIC_API_KEY", "Anthropic API Key", existing_config.get("ANTHROPIC_API_KEY", ""), is_secret=True
        )

        config["XAI_API_KEY"] = prompt_for_value(
            "XAI_API_KEY", "XAI (Grok) API Key", existing_config.get("XAI_API_KEY", ""), is_secret=True
        )

        config["OPENROUTER_API_KEY"] = prompt_for_value(
            "OPENROUTER_API_KEY", "OpenRouter API Key", existing_config.get("OPENROUTER_API_KEY", ""), is_secret=True
        )

    # Storage Configuration Section
    console.print("\n[bold cyan]═══ Storage Configuration ═══[/bold cyan]")
    console.print("[dim]Choose where to store conversation history[/dim]\n")

    storage_type = existing_config.get("ZEN_STORAGE_TYPE", "file")
    storage_choices = ["file", "redis", "memory"]
    console.print("Storage backends:")
    console.print("  [green]file[/green]   - Local file storage (recommended, zero dependencies)")
    console.print("  [yellow]redis[/yellow]  - Redis storage (for distributed/team environments)")
    console.print("  [red]memory[/red]  - In-memory storage (ephemeral, testing only)\n")

    config["ZEN_STORAGE_TYPE"] = Prompt.ask("Storage backend", choices=storage_choices, default=storage_type)

    # Redis configuration if redis selected
    if config["ZEN_STORAGE_TYPE"] == "redis":
        console.print("\n[bold yellow]Redis Configuration[/bold yellow]\n")
        config["REDIS_HOST"] = prompt_for_value(
            "REDIS_HOST", "Redis host", existing_config.get("REDIS_HOST", "localhost")
        )

        config["REDIS_PORT"] = prompt_for_value("REDIS_PORT", "Redis port", existing_config.get("REDIS_PORT", "6379"))

        config["REDIS_DB"] = prompt_for_value("REDIS_DB", "Redis database number", existing_config.get("REDIS_DB", "0"))

        redis_password = existing_config.get("REDIS_PASSWORD", "")
        if redis_password or Confirm.ask("Set Redis password?", default=False):
            config["REDIS_PASSWORD"] = prompt_for_value(
                "REDIS_PASSWORD", "Redis password", redis_password, is_secret=True
            )

        config["REDIS_KEY_PREFIX"] = prompt_for_value(
            "REDIS_KEY_PREFIX", "Redis key prefix", existing_config.get("REDIS_KEY_PREFIX", "zen:")
        )

    # Save configuration
    console.print()
    if Confirm.ask("[bold]Save configuration?[/bold]", default=True):
        try:
            # Preserve any existing keys not configured here
            final_config = existing_config.copy()
            final_config.update({k: v for k, v in config.items() if v})  # Only save non-empty values

            # Write .env file
            with open(env_file, "w") as f:
                f.write("# Zen CLI Configuration\n")
                f.write(f"# Generated by zen setup on {Path.home()}\n")
                f.write("# Edit this file manually or run 'zen setup' again to update\n\n")

                # API Keys section
                if any(k.endswith("_API_KEY") for k in final_config.keys()):
                    f.write("# ═══ API Keys ═══\n")
                    for key in sorted(final_config.keys()):
                        if key.endswith("_API_KEY") and final_config[key]:
                            f.write(f'{key}="{final_config[key]}"\n')
                    f.write("\n")

                # Storage configuration
                if "ZEN_STORAGE_TYPE" in final_config:
                    f.write("# ═══ Storage Configuration ═══\n")
                    f.write(f'ZEN_STORAGE_TYPE="{final_config["ZEN_STORAGE_TYPE"]}"\n')

                    if final_config["ZEN_STORAGE_TYPE"] == "redis":
                        for key in ["REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD", "REDIS_KEY_PREFIX"]:
                            if key in final_config and final_config[key]:
                                f.write(f'{key}="{final_config[key]}"\n')
                    f.write("\n")

                # Other configuration
                other_keys = [
                    k
                    for k in final_config.keys()
                    if not k.endswith("_API_KEY") and not k.startswith("REDIS_") and k != "ZEN_STORAGE_TYPE"
                ]
                if other_keys:
                    f.write("# ═══ Other Configuration ═══\n")
                    for key in sorted(other_keys):
                        if final_config[key]:
                            f.write(f'{key}="{final_config[key]}"\n')

            # Set secure permissions on .env file
            env_file.chmod(0o600)

            console.print()
            console.print(
                Panel.fit(
                    f"[bold green]✓ Configuration saved successfully![/bold green]\n\n"
                    f"Location: [cyan]{env_file}[/cyan]\n"
                    f"Permissions: [dim]600 (owner read/write only)[/dim]\n\n"
                    f"Test your setup with: [yellow]zen listmodels[/yellow]",
                    border_style="green",
                )
            )

            # MCP Registration
            _setup_mcp_registration(console, final_config)

            # Show summary of configured providers
            console.print("\n[bold]Configured Providers:[/bold]")
            if final_config.get("GEMINI_API_KEY"):
                console.print("  [green]✓[/green] Google Gemini")
            if final_config.get("OPENAI_API_KEY"):
                console.print("  [green]✓[/green] OpenAI")
            if final_config.get("ANTHROPIC_API_KEY"):
                console.print("  [green]✓[/green] Anthropic")
            if final_config.get("XAI_API_KEY"):
                console.print("  [green]✓[/green] XAI (Grok)")
            if final_config.get("OPENROUTER_API_KEY"):
                console.print("  [green]✓[/green] OpenRouter")

            console.print(f"\n[bold]Storage:[/bold] [cyan]{final_config.get('ZEN_STORAGE_TYPE', 'file')}[/cyan]")
            console.print()

        except Exception as e:
            console.print(f"\n[red]Error saving configuration:[/red] {str(e)}")
            sys.exit(1)
    else:
        console.print("\n[yellow]Configuration not saved.[/yellow]")
        sys.exit(0)


# ============================================================================
# CRITICAL TOOLS
# ============================================================================


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID for multi-step workflows (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue existing session with your findings/work results")
@click.option("--context-files", "-f", multiple=True, help="Context files to include")
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def planner(ctx, goal, session, continue_findings, context_files, model, output_json):
    """Generate sequential task plan for complex goals

    Multi-step workflow with automatic session management for workflow continuity.
    Sessions allow pausing and resuming workflows across multiple CLI invocations.

    \b
    WORKFLOW MODES:
      • Start new workflow: zen planner "goal"
      • Continue workflow:  zen planner --session <id> --continue "findings"

    \b
    HOW IT WORKS:
      1. Tool analyzes your goal and provides investigation steps
      2. You (or Claude Code) perform the requested investigation
      3. Continue the workflow with your findings
      4. Repeat until workflow is complete
      5. Sessions auto-expire after 3 hours

    \b
    FOR CLAUDE CODE USERS:
      The tool returns 'continuation_command' with embedded instructions.
      Claude Code will automatically continue the workflow by calling the
      command with investigation results until workflow completes.

    \b
    EXAMPLES:

      # Start a new planning workflow (session ID auto-generated)
      zen planner "Implement OAuth2 authentication"

      # Start with context files
      zen planner "Refactor auth module" -f auth.py -f config.py

      # Continue an existing workflow session
      zen planner --session planner_1234_abcd --continue "Found UserAuth class using JWT tokens..."

      # Use specific model
      zen planner "Add dark mode" --model gemini-pro

      # Get JSON output for programmatic use
      zen planner "Build API" --json

    \b
    SESSION MANAGEMENT:
      • Sessions automatically generated with format: planner_<timestamp>_<random>
      • Session state persists in ~/.zen/conversations/
      • Sessions expire after 3 hours of inactivity
      • Completed workflows automatically clean up their sessions
    """
    from utils.workflow_session import (
        build_continuation_arguments,
        enhance_with_continuation_instructions,
        generate_session_id,
        load_session_state,
        save_session_state,
    )

    try:
        from tools.planner import PlannerTool

        tool_name = "planner"

        # Determine if this is continuation or new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # CONTINUATION: Load existing session
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired")
                console.print("[yellow]Tip:[/yellow] Sessions expire after 3 hours. Start a new workflow:")
                console.print(f"  zen planner \"{goal or 'your goal'}\"")
                sys.exit(1)

            # Build continuation arguments from session state
            arguments = build_continuation_arguments(session_state, continue_findings, model)

            console.print(f"[dim]Continuing session {session_id} (step {arguments['step_number']})...[/dim]\n")

        else:
            # NEW WORKFLOW: Initialize with auto-generated or provided session ID
            if not goal:
                console.print("[red]Error:[/red] Goal is required for new workflows")
                console.print('[yellow]Usage:[/yellow] zen planner "your goal here"')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,  # Initial estimate
                "next_step_required": True,
                "findings": "",
                "files_checked": [],
                "relevant_files": list(context_files) if context_files else [],
                "relevant_context": [],
                "confidence": "exploring",
                "working_directory": os.getcwd(),
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(PlannerTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Planner workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to analyze")
@click.option(
    "--analysis-type",
    type=click.Choice(["architecture", "performance", "security", "quality", "general"]),
    default="general",
    help="Type of analysis to perform",
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def analyze(ctx, goal, session, continue_findings, files, analysis_type, model, output_json):
    """Comprehensive code analysis and architecture assessment

    Multi-step workflow with automatic session management for deep analysis.

    WORKFLOW MODES:
      • Start new workflow: zen analyze "Goal" --files *.py
      • Continue workflow:  zen analyze --session <id> --continue "findings"

    Examples:
        # Start new analysis
        zen analyze "Understand authentication flow" --files src/*.py
        zen analyze "Find performance issues" --analysis-type complexity

        # Continue analysis
        zen analyze --session analyze_xxx --continue "Found JWT implementation in auth.py"
    """
    tool_name = "analyze"

    try:
        from tools.analyze import AnalyzeTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen analyze "Understand architecture" --files src/*.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "confidence": "exploring",
                "analysis_type": analysis_type,
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(AnalyzeTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Analyze workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("question", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@thinking_mode_option
@click.option("--thinking-budget", type=int, help="Has no effect (kept so old scripts run); use --thinking-mode")
@click.option("--model", "-m", help="AI model to use (must support extended thinking)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def thinkdeep(ctx, question, session, continue_findings, thinking_mode, thinking_budget, model, output_json):
    """Extended reasoning mode for complex problems

    Multi-step workflow with deep reasoning for complex architectural and design decisions.
    Requires models that support extended thinking (e.g., Gemini 4 Carbon, GPT-6.3 Astra)

    WORKFLOW MODES:
      • Start new workflow: zen thinkdeep "Complex question"
      • Continue workflow:  zen thinkdeep --session <id> --continue "findings"

    Examples:
        # Start deep reasoning
        zen thinkdeep "How should we architect this microservice?"
        zen thinkdeep "Debug this race condition" --thinking-mode max

        # Continue reasoning
        zen thinkdeep --session thinkdeep_xxx --continue "Investigated and found..."
    """
    tool_name = "thinkdeep"

    try:
        from tools.thinkdeep import ThinkDeepTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not question:
                console.print(
                    "[red]Error:[/red] Question required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen thinkdeep "How should we architect this?"')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": question,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "working_directory": os.getcwd(),
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": [],
                "relevant_context": [],
                "confidence": "exploring",
                "reasoning_depth": "extended",
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        if thinking_budget:
            click.echo("Warning: --thinking-budget has no effect; use --thinking-mode", err=True)
        if thinking_mode:
            arguments["thinking_mode"] = thinking_mode

        # Execute workflow step
        result = asyncio.run(ThinkDeepTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"ThinkDeep workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("prompt_text", required=False)
@click.option("--cli-name", help="CLI client to invoke (gemini, codex, claude, grok)")
@click.option("--role", help="Role preset for the CLI (default, planner, codereviewer)")
@click.option(
    "--model",
    "-m",
    help="Model override for the target CLI (e.g. fable/opus/sonnet for claude, or a full model id)",
)
@click.option("--files", "-f", multiple=True, help="Files to pass to the CLI")
@click.option("--images", "-i", multiple=True, help="Images to pass to the CLI")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def clink(ctx, prompt_text, cli_name, role, model, files, images, output_json):
    """CLI-to-CLI bridge - spawn external AI CLIs as subagents

    NEW in v9.0.0: Recursive AI agents! Claude Code can spawn Codex,
    Codex can spawn Gemini CLI, etc. Offload tasks to fresh contexts.

    Examples:
        zen clink "Review auth module" --cli-name codex --role codereviewer
        zen clink "Implement dark mode" --cli-name claude --model fable
        zen clink "Search for best practices" --cli-name gemini
        zen clink "Quick check" --cli-name grok -m grok-4
    """
    prompt = prompt_text or click.prompt("Enter your prompt for the CLI")

    # Build arguments matching ClinkRequest schema. cli_name/role/model are
    # omitted when not provided so CLinkTool applies its own defaults (first
    # configured CLI, 'default' role, CLI-config model) - passing invalid
    # placeholders here breaks resolution.
    arguments = {
        "prompt": prompt,
        "absolute_file_paths": [os.path.abspath(f) for f in files] if files else [],
        "images": [os.path.abspath(i) for i in images] if images else [],
    }
    if cli_name:
        arguments["cli_name"] = cli_name
    if role:
        arguments["role"] = role
    if model:
        arguments["model"] = model
    # Note: working_directory removed - not in ClinkRequest schema

    try:
        from tools.clink import CLinkTool

        result = asyncio.run(CLinkTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to validate before commit")
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def precommit(ctx, goal, session, continue_findings, files, model, output_json):
    """Pre-commit validation and quality checks

    Multi-step workflow for comprehensive pre-commit validation.

    WORKFLOW MODES:
      • Start new workflow: zen precommit "Validate changes" --files *.py
      • Continue workflow:  zen precommit --session <id> --continue "findings"

    Examples:
        # Start validation
        zen precommit "Check code quality" --files src/*.py
        zen precommit "Validate commit" --files *.js --model gemini-pro

        # Continue validation
        zen precommit --session precommit_xxx --continue "Fixed linting issues"
    """
    tool_name = "precommit"

    try:
        from tools.precommit import PrecommitTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen precommit "Validate changes" --files src/*.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "confidence": "exploring",
                "path": os.getcwd(),
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(PrecommitTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Precommit workflow failed: {e}", exc_info=True)
        sys.exit(1)


# ============================================================================
# QUALITY TOOLS
# ============================================================================


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to generate tests for")
@click.option("--framework", help="Test framework (pytest, jest, etc.)")
@click.option(
    "--test-type",
    type=click.Choice(["unit", "integration", "e2e", "all"]),
    default="unit",
    help="Type of tests to generate",
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def testgen(ctx, goal, session, continue_findings, files, framework, test_type, model, output_json):
    """Generate comprehensive test suites

    Multi-step workflow for systematic test generation.

    WORKFLOW MODES:
      • Start new workflow: zen testgen "Generate tests" --files *.py
      • Continue workflow:  zen testgen --session <id> --continue "findings"

    Examples:
        # Start test generation
        zen testgen "Create unit tests" --files auth.py
        zen testgen "Generate API tests" --files api.js --framework jest

        # Continue test generation
        zen testgen --session testgen_xxx --continue "Analyzed auth.py structure"
    """
    tool_name = "testgen"

    try:
        from tools.testgen import TestGenTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen testgen "Generate unit tests" --files auth.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            # TestGenRequest carries no framework/test_type field, so the CLI's
            # options are folded into the step text rather than sent as keys
            # pydantic would silently discard.
            arguments = {
                "step": f"{goal} (framework: {framework or 'pytest'}, test type: {test_type})",
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "confidence": "exploring",
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(TestGenTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"TestGen workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to audit")
@click.option(
    "--focus",
    type=click.Choice(["owasp", "compliance", "infrastructure", "dependencies", "comprehensive"]),
    default="comprehensive",
    help="Security audit focus",
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def secaudit(ctx, goal, session, continue_findings, files, focus, model, output_json):
    """Security audit and vulnerability assessment

    Multi-step workflow for comprehensive security analysis.

    WORKFLOW MODES:
      • Start new workflow: zen secaudit "Audit security" --files *.py
      • Continue workflow:  zen secaudit --session <id> --continue "findings"

    Examples:
        # Start security audit
        zen secaudit "Check for vulnerabilities" --files auth.py
        zen secaudit "Audit authentication" --files api/*.js --focus auth

        # Continue audit
        zen secaudit --session secaudit_xxx --continue "Found SQL injection risk"
    """
    tool_name = "secaudit"

    try:
        from tools.secaudit import SecauditTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen secaudit "Check for vulnerabilities" --files auth.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "confidence": "exploring",
                "audit_focus": focus,
                "issues_found": [],
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(SecauditTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Secaudit workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to refactor")
@click.option(
    "--refactor-type",
    type=click.Choice(["readability", "performance", "maintainability", "codesmells", "all"]),
    default="codesmells",
    help="Type of refactoring to perform",
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def refactor(ctx, goal, session, continue_findings, files, refactor_type, model, output_json):
    """Code refactoring suggestions and improvements

    Multi-step workflow for systematic refactoring analysis.

    WORKFLOW MODES:
      • Start new workflow: zen refactor "Improve code" --files *.py
      • Continue workflow:  zen refactor --session <id> --continue "findings"

    Examples:
        # Start refactoring
        zen refactor "Improve readability" --files legacy.py
        zen refactor "Optimize performance" --files utils.js --refactor-type performance

        # Continue refactoring
        zen refactor --session refactor_xxx --continue "Identified code smells"
    """
    tool_name = "refactor"

    try:
        from tools.refactor import RefactorTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen refactor "Improve readability" --files legacy.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "findings": f"Initializing {tool_name} workflow",
                "files_checked": [],
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "confidence": "exploring",
                "refactor_type": refactor_type,
                "focus_areas": [],
                "issues_found": [],
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(RefactorTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Refactor workflow failed: {e}", exc_info=True)
        sys.exit(1)


# ============================================================================
# UTILITY TOOLS
# ============================================================================


@cli.command()
@click.argument("goal", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--files", "-f", multiple=True, help="Files to document")
@click.option(
    "--style",
    type=click.Choice(["docstring", "markdown", "jsdoc", "godoc"]),
    default="docstring",
    help="Documentation style",
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def docgen(ctx, goal, session, continue_findings, files, style, model, output_json):
    """Generate comprehensive documentation

    Multi-step workflow for systematic documentation generation.

    WORKFLOW MODES:
      • Start new workflow: zen docgen "Document code" --files *.py
      • Continue workflow:  zen docgen --session <id> --continue "findings"

    Examples:
        # Start documentation
        zen docgen "Generate API docs" --files api.py
        zen docgen "Document utilities" --files utils.js --style jsdoc

        # Continue documentation
        zen docgen --session docgen_xxx --continue "Analyzed module structure"
    """
    tool_name = "docgen"

    try:
        from tools.docgen import DocgenTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not goal:
                console.print(
                    "[red]Error:[/red] Goal required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen docgen "Generate API documentation" --files api.py')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": goal,
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "working_directory": os.getcwd(),
                "findings": "Discovery phase - identifying files needing documentation",
                "relevant_files": list(files) if files else [],
                "relevant_context": [],
                "num_files_documented": 0,
                "total_files_to_document": 0,
                "document_complexity": True,
                "document_flow": True,
                "update_existing": True,
                "comments_on_complex_logic": True,
                "style": style,
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(DocgenTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Docgen workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("target", required=False)
@click.option("--session", "-s", help="Session ID (auto-generated if not provided)")
@click.option("--continue", "continue_findings", help="Continue with findings/work results")
@click.option("--depth", type=int, default=3, help="Trace depth (default: 3)")
@click.option(
    "--trace-mode", type=click.Choice(["forward", "backward", "both", "ask"]), default="ask", help="Trace direction"
)
@click.option("--model", "-m", help="AI model to use (default: auto)")
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def tracer(ctx, target, session, continue_findings, depth, trace_mode, model, output_json):
    """Trace code execution flow and dependencies

    Multi-step workflow for systematic code flow tracing.

    WORKFLOW MODES:
      • Start new workflow: zen tracer "handleRequest"
      • Continue workflow:  zen tracer --session <id> --continue "findings"

    Examples:
        # Start tracing
        zen tracer "handleRequest function"
        zen tracer "auth.py authentication flow" --depth 5

        # Continue tracing
        zen tracer --session tracer_xxx --continue "Traced to middleware.py"
    """
    tool_name = "tracer"

    try:
        from tools.tracer import TracerTool
        from utils.workflow_session import (
            build_continuation_arguments,
            enhance_with_continuation_instructions,
            generate_session_id,
            load_session_state,
            save_session_state,
        )

        # Determine continuation vs new workflow
        is_continuation = bool(continue_findings and session)

        if is_continuation:
            # Load session and build continuation arguments
            session_id = session
            session_state = load_session_state(session_id)

            if not session_state:
                console.print(f"[red]Error:[/red] Session '{session_id}' not found or expired (TTL: 3 hours)")
                sys.exit(1)

            console.print(f"[dim]Continuing session {session_id} (step {session_state['step_number'] + 1})...[/dim]\n")
            arguments = build_continuation_arguments(session_state, continue_findings, model)

        else:
            # Start new workflow
            if not target:
                console.print(
                    "[red]Error:[/red] Target required for new workflow. Use --session and --continue for continuation."
                )
                console.print('Example: zen tracer "handleRequest function"')
                sys.exit(1)

            session_id = session or generate_session_id(tool_name)

            arguments = {
                "step": f"Beginning trace analysis of: {target}",
                "step_number": 1,
                "total_steps": 5,
                "next_step_required": True,
                "working_directory": os.getcwd(),
                "findings": f"Beginning trace analysis of: {target}",
                "files_checked": [],
                "relevant_files": [],
                "relevant_context": [],
                "trace_mode": trace_mode,
                "target_description": target,
                "depth": depth,
            }

            if model:
                arguments["model"] = model

            console.print(f"[dim]Starting new workflow session: {session_id}[/dim]\n")

        # Execute workflow step
        result = asyncio.run(TracerTool().execute(arguments))
        result_data = json.loads(result[0].text)

        # Save session state for next step (if needed)
        if result_data.get("next_step_required", False):
            save_session_state(session_id, tool_name, result_data, arguments)

        # Enhance response with continuation instructions
        enhanced_result = enhance_with_continuation_instructions(result_data, session_id, tool_name)

        # Present results
        if output_json:
            console.print_json(data=enhanced_result)
        else:
            _present_workflow_step(enhanced_result, session_id, tool_name)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        logger.error(f"Tracer workflow failed: {e}", exc_info=True)
        sys.exit(1)


@cli.command()
@click.argument("statement", nargs=-1, required=True)
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def challenge(ctx, statement, output_json):
    """Challenge assumptions and explore alternatives

    Wraps statements in critical thinking instructions to encourage
    thoughtful analysis rather than reflexive agreement.

    Examples:
        zen challenge "We need a microservice architecture"
        zen challenge "Redis is the best choice for session storage"
        zen challenge "We should use GraphQL instead of REST"
    """
    # Join all statement words into single prompt
    full_statement = " ".join(statement)

    # Build arguments matching ChallengeRequest schema
    arguments = {
        "prompt": full_statement,  # Only field in ChallengeRequest
    }
    # Note: context, model, working_directory removed - not in schema

    try:
        from tools.challenge import ChallengeTool

        result = asyncio.run(ChallengeTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


@cli.command()
@click.argument("query", nargs=-1, required=True)
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@click.pass_context
def apilookup(ctx, query, output_json):
    """Look up API documentation and usage examples

    Provides instructions for web search to find latest API/SDK documentation,
    version info, breaking changes, and migration guides.

    Examples:
        zen apilookup express
        zen apilookup "flask 3.0 latest features"
        zen apilookup "react hooks API 2025"
    """
    # Join all query words into single prompt
    full_query = " ".join(query)

    # Build arguments matching LookupRequest schema
    arguments = {
        "prompt": full_query,  # Only field in LookupRequest
    }
    # Note: version, model, working_directory removed - not in schema

    try:
        from tools.apilookup import LookupTool

        result = asyncio.run(LookupTool().execute(arguments))

        if output_json:
            print_result_json(result)
        else:
            print_result_human(result)

    except Exception as e:
        console.print(f"[red]Error:[/red] {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    cli(obj={})
